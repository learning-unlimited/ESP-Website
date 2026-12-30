from django.db import migrations


def order_teacher_modules(apps, schema_editor):
    """In each program, put Teacher Availability before Teacher Class
    Registration, and Teacher Class Previewing after it, so that "Manage Your
    Classes" shows first on the teacher registration main page."""
    ProgramModule = apps.get_model('program', 'ProgramModule')
    ProgramModuleObj = apps.get_model('modules', 'ProgramModuleObj')

    ProgramModule.objects.filter(handler='TeacherPreviewModule', module_type='teach').update(seq=20)

    def pmos(handler):
        by_program = {}
        for pmo in ProgramModuleObj.objects.filter(module__handler=handler, module__module_type='teach'):
            by_program.setdefault(pmo.program_id, []).append(pmo)
        return by_program

    class_regs = pmos('TeacherClassRegModule')
    availabilities = pmos('AvailabilityModule')
    previews = pmos('TeacherPreviewModule')
    profiles = pmos('TeacherRegProfileModule')

    for program_id, regs in class_regs.items():
        class_reg = min(regs, key=lambda pmo: pmo.seq)
        profile_seq = max((pmo.seq for pmo in profiles.get(program_id, [])), default=0)
        for availability in availabilities.get(program_id, []):
            if availability.seq < class_reg.seq:
                continue
            # Keep availability after the profile; move class registration instead if needed.
            if class_reg.seq - 1 > profile_seq:
                availability.seq = class_reg.seq - 1
                availability.save(update_fields=['seq'])
            else:
                class_reg.seq = availability.seq + 1
                class_reg.save(update_fields=['seq'])
        latest_class_reg_seq = max(pmo.seq for pmo in regs)
        for preview in previews.get(program_id, []):
            if preview.seq <= latest_class_reg_seq:
                preview.seq = max(20, latest_class_reg_seq + 10)
                preview.save(update_fields=['seq'])

    # A program may have Teacher Class Registration enabled before its row is created; the row
    # is created later at the default seq (10), so previewing must already come after that.
    for program_id, program_previews in previews.items():
        if program_id in class_regs:
            continue
        for preview in program_previews:
            if preview.seq <= 10:
                preview.seq = 20
                preview.save(update_fields=['seq'])


class Migration(migrations.Migration):

    dependencies = [
        ("modules", "0058_show_checklist"),
        ("program", "0050_scheduleconstraint_autocorrect"),
    ]

    operations = [
        migrations.RunPython(order_teacher_modules, migrations.RunPython.noop),
    ]
