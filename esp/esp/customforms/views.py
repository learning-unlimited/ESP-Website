from copy import deepcopy
import functools
import json
import logging
import os

from django.conf import settings
from django.db import transaction
from django.shortcuts import redirect
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.urls import reverse
from django.db import connection, models
from django.core.exceptions import ObjectDoesNotExist
from django.core.serializers.json import DjangoJSONEncoder

from esp.customforms.models import *
from esp.program.models import Program
from esp.customforms.DynamicModel import DynamicModelHandler as DMH
from esp.customforms.DynamicForm import FormHandler
from esp.customforms.linkfields import cf_cache
from esp.tagdict.models import Tag
from django.contrib.contenttypes.models import ContentType
from django.contrib.auth.decorators import login_required

from esp.users.models import ESPUser
from esp.middleware import ESPError, Http403
from esp.utils.web import render_to_response, zip_download, error404

logger = logging.getLogger(__name__)

def test_func(user):
    return user.is_authenticated and (user.is_morphed() or user.isTeacher() or user.isAdministrator())

def form_builder_required(view):
    """Send anonymous users to log in, and refuse logged-in users who fail test_func.

    user_passes_test would send both to the login page, which sends a
    logged-in user straight back: a redirect loop.
    """
    @functools.wraps(view)
    def _view(request, *args, **kwargs):
        if not test_func(request.user):
            raise Http403('Only teachers and administrators can use custom forms.')
        return view(request, *args, **kwargs)
    return login_required(_view)

@form_builder_required
def landing(request):
    forms = Form.objects.all().order_by('-link_type', '-link_id', '-id')
    if not (request.user.isAdministrator() or request.user.is_morphed()):
        forms = forms.filter(created_by=request.user)
    for form in forms:
        if form.link_type in list(cf_cache.only_fkey_models.keys()):
            if form.link_id == -1:
                form.link_obj = "User's choice"
            else:
                try:
                    form.link_obj = cf_cache.only_fkey_models[form.link_type].objects.get(id=form.link_id)
                except ObjectDoesNotExist:
                    form.link_obj = "(deleted)"
    return render_to_response("customforms/landing.html", request, {'form_list': forms})

@form_builder_required
def formBuilder(request):
    prog_list = Program.objects.all()
    form_list = Form.objects.all().order_by('-id')
    if not (request.user.isAdministrator() or request.user.is_morphed()):
        form_list = form_list.filter(created_by=request.user)
    context = {'prog_list': prog_list, 'form_list': form_list, 'only_fkey_models': list(cf_cache.only_fkey_models.keys())}
    builder_config = {
        'programs': [{'id': prog.id, 'name': prog.niceName()} for prog in prog_list.order_by('-id')],
        'forms': [{'id': form.id, 'title': form.title} for form in form_list],
        'edit': None,
        'edit_error': '',
    }
    if 'edit' in request.GET and request.GET.get('edit'):
        context['edit'] = request.GET.get('edit')
        try:
            edit_id = int(context['edit'])
        except ValueError:
            edit_id = None
        #   The builder only offers forms from the user's own list
        if edit_id is not None and form_list.filter(id=edit_id).exists():
            builder_config['edit'] = edit_id
        else:
            builder_config['edit_error'] = f'Form {context["edit"]} was not found, or you do not have permission to edit it.'
    context['builder_config'] = builder_config
    return render_to_response('customforms/index.html', request, context)

@form_builder_required
def formBuilderData(request):
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            data = {}
            data['only_fkey_models'] = list(cf_cache.only_fkey_models.keys())
            data['link_fields'] = {}
            for category, category_info in cf_cache.link_fields.items():
                data['link_fields'][category] = {}
                data['link_fields'][category].update(category_info['fields'])

            return HttpResponse(json.dumps(data))
    return HttpResponse(status=400)

@form_builder_required
def getPerms(request):
    """
    Returns the various permissions available for the current program via AJAX.
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            try:
                prog_id = int(request.GET['prog_id'])
            except (KeyError, ValueError):
                return HttpResponse(status=400)
            try:
                prog = Program.objects.get(pk=prog_id)
            except Program.DoesNotExist:
                return error404(request)
            perms = {'teachers': [], 'students': []}
            for module in prog.getModules(None):
                teach_desc = module.teacherDesc()
                stud_desc = module.studentDesc()
                if teach_desc:
                    for k, v in teach_desc.items():
                        perms['teachers'].append([k, v])
                elif stud_desc:
                    for k, v in stud_desc.items():
                        perms['students'].append([k, v])
            return HttpResponse(json.dumps(perms))
    return HttpResponse(status=400)

def check_no_anonymous_link_fields(anonymous, metadata):
    """
    Raises an error if an anonymous form contains linked fields, since their
    answers are stored in the submitting user's own records
    """
    if not anonymous:
        return
    for page in metadata['pages']:
        for section in page['sections']:
            for field in section['fields']:
                if cf_cache.isLinkField(field['data']['field_type']):
                    raise ESPError('Anonymous forms cannot contain linked fields.', log=False)

@form_builder_required
@transaction.atomic
def onSubmit(request):
    #Stores form metadata in the database.

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'POST':
            try:
                metadata = json.loads(request.body)
                fields = []

                # truncating field lengths to the character limits specified
                title = (metadata.get('title') or '').strip()
                title = title[0:Form._meta.get_field('title').max_length]
                link_type = metadata['link_type'][0:Form._meta.get_field('link_type').max_length]
                perms = metadata['perms'][0:Form._meta.get_field('perms').max_length]
                success_message = metadata['success_message'][0:Form._meta.get_field('success_message').max_length]
                success_url = metadata['success_url'][0:Form._meta.get_field('success_url').max_length]

                # Validate that title is not empty or missing
                if not title or not title.strip():
                    raise ESPError('Form Name/Title is required and cannot be empty.', log=False)

                check_no_anonymous_link_fields(metadata['anonymous'], metadata)

                # Creating form
                form = Form.objects.create(title=title,
                    description=metadata['desc'], created_by=request.user, link_type=link_type,
                    link_id=int(metadata['link_id']), anonymous=metadata['anonymous'], perms=perms,
                    success_message=success_message, success_url=success_url
                    )

                # Set up tag to associate form with registration module
                if 'link_module' in metadata:
                    try:
                        prog = Program.objects.get(id=metadata['link_id'])
                    except Program.DoesNotExist:
                        raise ESPError(f'No program with ID {metadata["link_id"]}', log=False)
                    if not prog.hasModule(metadata['link_module']):
                        raise ESPError(f'Program does not have {metadata["link_module"]} enabled', log=False)
                    if metadata['link_module'] == 'StudentCustomFormModule':
                        Tag.setTag(key='learn_extraform_id', value=form.id, target=prog)
                    elif metadata['link_module'] == 'TeacherCustomFormModule':
                        Tag.setTag(key='teach_extraform_id', value=form.id, target=prog)
                    elif metadata['link_module'] == 'TeacherQuizModule':
                        Tag.setTag(key='quiz_form_id', value=form.id, target=prog)
                    else:
                        raise ESPError(f'Module {metadata["link_module"]} does not use a custom form or is not implemented', log=False)

                # Inserting pages
                for page in metadata['pages']:
                    new_page = Page.objects.create(form=form, seq=int(page['seq']))

                    # inserting sections
                    for section in page['sections']:
                        new_section = Section.objects.create(page=new_page, title=section['data']['question_text'],
                            description=section['data']['help_text'], seq=int(section['data']['seq'])
                            )

                        # inserting fields
                        for field in section['fields']:
                            new_field = Field.objects.create(form=form, section=new_section, field_type=field['data']['field_type'],
                                seq=int(field['data']['seq']), label=field['data']['question_text'], help_text=field['data']['help_text'],
                                required=field['data']['required']
                                )

                            fields.append( (new_field.id, new_field.field_type) )

                            # inserting other attributes, if any
                            for atype, aval in field['data']['attrs'].items():
                                new_attr = Attribute.objects.create(field=new_field, attr_type=atype, value=aval)

                dynH = DMH(form=form, fields=fields)
                dynH.createTable()

                return HttpResponse('OK')
            except Exception as err:
                #   Rollback any changes if an error is raised
                transaction.set_rollback(True)
                return JsonResponse({'message': str(err)}, status=400)
    return HttpResponse(status=400)

def get_or_create_altered_obj(model, initial_id, **attrs):
    if model.objects.filter(id=initial_id).exists():
        obj = model.objects.get(id=initial_id)
        old_obj = deepcopy(obj)
        obj.__dict__.update(attrs)
        obj.save()
        created = False
    else:
        obj = model.objects.create(**attrs)
        old_obj = None
        created = True
    return (obj, old_obj, created)

def get_new_or_altered_obj(*args, **kwargs):
    return get_or_create_altered_obj(*args, **kwargs)[0]

@form_builder_required
@transaction.atomic
def onModify(request):
    """
    Handles form modifications
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'POST':
            try:
                metadata = json.loads(request.body)
                try:
                    #   Locked until this save commits, so a metadata read for the same form waits for it
                    form = Form.objects.select_for_update().get(id=int(metadata['form_id']))

                except (Form.DoesNotExist, ValueError):
                    raise ESPError(f'Form {metadata["form_id"]} not found', log=False)

                dmh = DMH(form=form)
                link_models_list = []     # Stores a cache of link models that should not be removed

                # Populating the old fields list
                dmh._getModelFieldList()

                # Validate and normalize title (truncate to max_length like onSubmit does)
                title_raw = (metadata.get('title') or '').strip()
                title_normalized = title_raw[0:Form._meta.get_field('title').max_length]
                if not title_normalized or not title_normalized.strip():
                    raise ESPError('Form Name/Title is required and cannot be empty.', log=False)

                check_no_anonymous_link_fields(form.anonymous, metadata)

                # NOT updating 'anonymous'
                form.__dict__.update(title=title_normalized, description=metadata['desc'], perms=metadata['perms'],
                    success_message=metadata['success_message'], success_url=metadata['success_url']
                    )

                form.save()

                # Delete old tags associated with this form
                Tag.objects.filter(value=form.id, key__in=['learn_extraform_id', 'teach_extraform_id', 'quiz_form_id']).delete()

                # Set up tag to associate form with registration module
                if 'link_module' in metadata:
                    try:
                        prog = Program.objects.get(id=metadata['link_id'])
                    except Program.DoesNotExist:
                        raise ESPError(f'No program with ID {metadata["link_id"]}', log=False)
                    if not prog.hasModule(metadata['link_module']):
                        raise ESPError(f'Program does not have {metadata["link_module"]} enabled', log=False)
                    if metadata['link_module'] == 'StudentCustomFormModule':
                        Tag.setTag(key='learn_extraform_id', value=form.id, target=prog)
                    elif metadata['link_module'] == 'TeacherCustomFormModule':
                        Tag.setTag(key='teach_extraform_id', value=form.id, target=prog)
                    elif metadata['link_module'] == 'TeacherQuizModule':
                        Tag.setTag(key='quiz_form_id', value=form.id, target=prog)
                    else:
                        raise ESPError(f'Module {metadata["link_module"]} does not use a custom form or is not implemented', log=False)

                # Check if only_fkey links have changed
                if form.link_type != metadata['link_type'] or form.link_id != metadata['link_id']:
                    dmh.change_only_fkey(form, form.link_type, metadata['link_type'], metadata['link_id'])

                curr_keys = {'pages': [], 'sections': [], 'fields': []}
                old_pages = Page.objects.filter(form=form)
                old_sections = Section.objects.filter(page__in=old_pages)
                old_fields = Field.objects.filter(form=form)
                for page in metadata['pages']:
                    curr_page = get_new_or_altered_obj(Page, page['parent_id'], form=form, seq=int(page['seq']))
                    curr_keys['pages'].append(curr_page.id)
                    for section in page['sections']:
                        curr_sect = get_new_or_altered_obj(Section, section['data']['parent_id'],
                                    page=curr_page, title=section['data']['question_text'],
                                    description=section['data']['help_text'], seq=int(section['data']['seq'])
                                    )
                        curr_keys['sections'].append(curr_sect.id)
                        for field in section['fields']:
                            (curr_field, old_field, field_created) = get_or_create_altered_obj(Field, field['data']['parent_id'],
                                                        form=form, section=curr_sect, field_type=field['data']['field_type'],
                                                        seq=int(field['data']['seq']), label=field['data']['question_text'],
                                                        help_text=field['data']['help_text'], required=field['data']['required']
                                                        )
                            if field_created:
                                # Check for link field
                                if cf_cache.isLinkField(curr_field.field_type):
                                    dmh.addLinkFieldColumn(curr_field)
                                else: dmh.addField(curr_field)
                            elif not cf_cache.isLinkField(curr_field.field_type):
                                dmh.updateField(curr_field, old_field)

                            # Store a reference to the linked model so that we don't drop it from the table.
                            if cf_cache.isLinkField(curr_field.field_type):
                                model_cls = cf_cache.modelForLinkField(curr_field.field_type)
                                if model_cls.__name__ not in link_models_list: link_models_list.append(model_cls.__name__)

                            for atype, aval in field['data']['attrs'].items():
                                curr_field.set_attribute(atype, aval)
                            curr_field.clean_attributes(list(field['data']['attrs'].keys()))

                            curr_keys['fields'].append(curr_field.id)

                del_fields = old_fields.exclude(id__in=curr_keys['fields'])
                for df in del_fields:
                    # Check for link fields
                    if cf_cache.isLinkField(df.field_type):
                        model_cls = cf_cache.modelForLinkField(df.field_type)
                        if model_cls.__name__ not in link_models_list:
                            # This column needs to be dropped
                            dmh.removeLinkField(df)
                    else:
                        dmh.removeField(df)
                del_fields.delete()

                old_sections.exclude(id__in=curr_keys['sections']).delete()
                old_pages.exclude(id__in=curr_keys['pages']).delete()

                return HttpResponse('OK')
            except Exception as err:
                #   Rollback any changes if an error is raised
                transaction.set_rollback(True)
                return JsonResponse({'message': str(err)}, status=400)
    return HttpResponse(status=400)

def hasPerm(user, form):
    """
    Checks if this user qualifies to view this form
    """
    if (not form.anonymous or form.perms!="") and not user.is_authenticated:
        return False, "You need to be logged in to view this form."
    if form.perms == "":
        return True, ""
    else:
        perms_list = form.perms.strip(',').split(',')
        main_perm = perms_list[0]
        prog_id = ""
        sub_perms = None
        if len(perms_list)>1:
            prog_id = perms_list[1]
            if len(perms_list)>2:
                sub_perms = perms_list[2:]
        Qlist = []
        Qlist.append(ESPUser.getAllOfType(main_perm))  # Check -> what to do with students?
        if sub_perms:
            if prog_id != "":
                prog = Program.objects.get(pk=int(prog_id))
                all_Qs = prog.getLists(QObjects=True)
                for perm in sub_perms:
                    Qlist.append(all_Qs[perm]['list'])
        if ESPUser.objects.filter(id=user.id).filter(*Qlist).exists():
            return True, ""
        else:
            return False, "You are not permitted to view this form."


def viewForm(request, form_id):
    """
    Form viewing and submission
    """
    try:
        form_id = int(form_id)
        form = Form.objects.get(pk=form_id)
    except (ValueError, Form.DoesNotExist):
        return error404(request)

    perm, error_text = hasPerm(request.user, form)
    if not perm:
        return render_to_response('customforms/error.html', request, {'error_text': error_text})
    fh = FormHandler(form=form, request=request, user=request.user)

    return fh.get_wizard_view()

def success(request, form_id):
    """
    Successful form submission
    """
    try:
        form_id = int(form_id)
        form = Form.objects.get(pk=form_id)
    except (ValueError, Form.DoesNotExist):
        return error404(request)

    return render_to_response('customforms/success.html', request, {'success_message': form.success_message,
                                                            'success_url': form.success_url})

@login_required
def viewResponse(request, form_id):
    """
    Viewing response data
    """
    if not (request.user.isTeacher() or request.user.isAdministrator() or request.user.is_morphed(request)):
        return HttpResponseRedirect(reverse('home'))

    try:
        form_id = int(form_id)
        form = Form.objects.get(pk=form_id)
    except (ValueError, Form.DoesNotExist):
        return error404(request)
    if not request.user.isAdministrator() and not request.user.is_morphed(request) and form.created_by_id != request.user.id:
        raise Http403('You do not have permission to view responses for this form.')
    return render_to_response('customforms/view_results.html', request, {'form': form})

@form_builder_required
def getExcelData(request, form_id):
    """
    Returns the response data as an excel spreadsheet
    """

    try:
        form_id = int(form_id)
        form = Form.objects.get(pk=form_id)
    except (ValueError, Form.DoesNotExist):
        return error404(request)
    if not request.user.isAdministrator() and not request.user.is_morphed(request) and form.created_by_id != request.user.id:
        raise Http403('You do not have permission to download responses for this form.')
    fh = FormHandler(form=form, request=request)
    wbk = fh.getResponseExcel()
    response = HttpResponse(wbk.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    response['Content-Disposition']=f'attachment; filename={form.title}.xlsx'
    return response

@form_builder_required
def getData(request):
    """
    Returns response data via Ajax
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            try:
                form_id = int(request.GET['form_id'])
                form = Form.objects.get(pk=form_id)
            except (KeyError, ValueError, Form.DoesNotExist):
                return error404(request)
            if not request.user.isAdministrator() and not request.user.is_morphed(request) and form.created_by_id != request.user.id:
                raise Http403('You do not have permission to view responses for this form.')
            fh = FormHandler(form=form, request=request)
            resp_data = json.dumps(fh.getResponseData(form), cls=DjangoJSONEncoder)
            return HttpResponse(resp_data)
    return HttpResponse(status=400)

@form_builder_required
def bulkDownloadFiles(request):
    """
    Returns a download of a zip file containing all of the file responses to a single custom form field
    """
    if request.method == 'GET':
        try:
            form_id = int(request.GET['form_id'])
            question_name = request.GET['question_name']
        except (ValueError, KeyError):
            return HttpResponse(status=400)
        try:
            form = Form.objects.get(pk=form_id)
        except Form.DoesNotExist:
            return error404(request)
        if not request.user.isAdministrator() and not request.user.is_morphed(request) and form.created_by_id != request.user.id:
            raise Http403('You do not have permission to download files for this form.')
        dmh = DMH(form=form)
        dyn = dmh.createDynModel()
        #   Only file questions hold paths; any other answer is free text.
        fields = {field.attname: field for field in dyn._meta.concrete_fields}
        if not isinstance(fields.get(question_name), models.FileField):
            return error404(request)
        filenames = [resp[question_name] for resp in dyn.objects.all().values()]
        #   Stored paths are relative to MEDIA_ROOT; os.path.join() leaves the
        #   absolute paths that older versions stored unchanged.
        return zip_download([os.path.join(settings.MEDIA_ROOT, filename) for filename in filenames if filename], 'surveyfiles')
    return HttpResponse(status=400)

@form_builder_required
def getRebuildData(request):
    """
    Returns form metadata for rebuilding via AJAX
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            try:
                form_id = int(request.GET['form_id'])
            except (KeyError, ValueError):
                return HttpResponse(status=400)
            #   Waits for any save of this form still in progress and holds the lock while reading,
            #   so the builder never reads it half-done or stale
            with transaction.atomic():
                try:
                    form = Form.objects.select_for_update().get(pk=form_id)
                except Form.DoesNotExist:
                    return JsonResponse({'message': f'Form {form_id} not found.'}, status=404)
                if not request.user.isAdministrator() and not request.user.is_morphed(request) and form.created_by_id != request.user.id:
                    return JsonResponse({'message': 'You do not have permission to edit or copy this form.'}, status=403)
                fh = FormHandler(form=form, request=request)
                try:
                    return JsonResponse(fh.rebuildData())
                except Exception:
                    logger.exception('Could not rebuild metadata for form %s', form_id)
                    return JsonResponse({'message': 'The form’s data could not be read.'}, status=400)
    return HttpResponse(status=400)

@form_builder_required
def get_links(request):
    """
    Returns the instances for the specified model, to link to in the form builder.
    """
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            try:
                link_model = cf_cache.only_fkey_models[request.GET['link_model']]
            except KeyError:
                try:
                    link_model = cf_cache.link_fields[request.GET['link_model']]['model']
                except KeyError:
                    return HttpResponse(status=400)
            link_objects = link_model.objects.all().order_by('-id')
            retval = []
            for obj in link_objects:
                retval.append({'id': obj.id, 'name': str(obj)})

            return HttpResponse(json.dumps(retval))
    return HttpResponse(status=400)

@form_builder_required
def get_modules(request):
    """
    Returns the modules that are enabled for the program that use custom forms.
    """
    # Not really sure there's an easier way to track which modules use custom forms,
    # so we'll just need to update these if they change
    teach_handlers = ['TeacherCustomFormModule', 'TeacherQuizModule']
    learn_handlers = ['StudentCustomFormModule']
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        if request.method == 'GET':
            try:
                prog_id = int(request.GET['program'])
            except (ValueError, KeyError):
                return HttpResponse(status=400)
            try:
                prog = Program.objects.get(id=prog_id)
            except Program.DoesNotExist:
                return error404(request)
            retval = {'learn': [(mod.module.handler, mod.module.admin_title) for mod in prog.getModules(tl = 'learn') if mod.module.handler in learn_handlers],
                      'teach': [(mod.module.handler, mod.module.admin_title) for mod in prog.getModules(tl = 'teach') if mod.module.handler in teach_handlers]}
            return HttpResponse(json.dumps(retval))
    return HttpResponse(status=400)
