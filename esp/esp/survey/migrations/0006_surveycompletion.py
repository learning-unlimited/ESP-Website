"""Add SurveyCompletion, which records which survey a user filled out.

Completion used to be stored per program (a teacher_survey or student_survey
Record) and per section (a SurveyCompleted StudentRegistration), so it counted
for every survey of the program.  Existing completions are copied to every
survey they counted for, so nobody is asked to fill out a survey again.
"""

from collections import defaultdict
import datetime

from django.db import migrations, models
import django.db.models.deletion
import esp.db.fields

EVENT_CATEGORIES = {'teacher_survey': 'teach', 'student_survey': 'learn'}
BATCH_SIZE = 1000


def copy_existing_completions(apps, schema_editor):
    Survey = apps.get_model('survey', 'Survey')
    SurveyCompletion = apps.get_model('survey', 'SurveyCompletion')
    Record = apps.get_model('users', 'Record')
    StudentRegistration = apps.get_model('program', 'StudentRegistration')

    surveys = defaultdict(list)
    for survey_id, program_id, category in Survey.objects.filter(program__isnull=False).values_list('id', 'program_id', 'category'):
        surveys[program_id].append((survey_id, category))
    if not surveys:
        return
    program_ids = list(surveys)

    completions = []

    def flush():
        SurveyCompletion.objects.bulk_create(completions, ignore_conflicts=True, batch_size=BATCH_SIZE)
        completions.clear()

    #   General questions: the record counted for every survey of that kind in the program
    #   (Record.user_completed ignores records dated in the future, so skip those)
    general = Record.objects.filter(
        event__name__in=list(EVENT_CATEGORIES), program_id__in=program_ids, user__isnull=False,
        time__lte=datetime.datetime.now(),
    ).values_list('user_id', 'program_id', 'event__name').distinct()
    for user_id, program_id, event in general.iterator():
        for survey_id, category in surveys[program_id]:
            if category == EVENT_CATEGORIES[event]:
                completions.append(SurveyCompletion(user_id=user_id, survey_id=survey_id))
        if len(completions) >= BATCH_SIZE:
            flush()

    #   Per-class questions: the registration counted for every survey in the program
    per_section = StudentRegistration.objects.filter(
        relationship__name='SurveyCompleted', section__parent_class__parent_program_id__in=program_ids,
    ).values_list('user_id', 'section_id', 'section__parent_class__parent_program_id').distinct()
    for user_id, section_id, program_id in per_section.iterator():
        for survey_id, _ in surveys[program_id]:
            completions.append(SurveyCompletion(user_id=user_id, survey_id=survey_id, section_id=section_id))
        if len(completions) >= BATCH_SIZE:
            flush()

    flush()


class Migration(migrations.Migration):

    dependencies = [
        ('program', '0050_scheduleconstraint_autocorrect'),
        ('survey', '0005_answer_migration'),
        ('users', '0052_alter_userforwarder_source'),
    ]

    operations = [
        migrations.CreateModel(
            name='SurveyCompletion',
            fields=[
                ('id', models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('time', models.DateTimeField(default=datetime.datetime.now)),
                ('section', esp.db.fields.AjaxForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, to='program.classsection')),
                ('survey', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, to='survey.survey')),
                ('user', esp.db.fields.AjaxForeignKey(on_delete=django.db.models.deletion.CASCADE, to='users.espuser')),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(condition=models.Q(('section__isnull', True)), fields=('user', 'survey'), name='unique_general_survey_completion'),
                    models.UniqueConstraint(condition=models.Q(('section__isnull', False)), fields=('user', 'survey', 'section'), name='unique_section_survey_completion'),
                ],
            },
        ),
        migrations.RunPython(copy_existing_completions, migrations.RunPython.noop),
    ]
