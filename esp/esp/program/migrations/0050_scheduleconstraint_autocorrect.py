from django.db import migrations, models


def carry_over_autocorrect(apps, schema_editor):
    """ A constraint had autocorrect turned on if it had any on_failure code. """
    ScheduleConstraint = apps.get_model('program', 'ScheduleConstraint')
    ScheduleConstraint.objects.exclude(on_failure='').update(autocorrect=True)


class Migration(migrations.Migration):

    dependencies = [
        ('program', '0049_scheduleconstraint_enforce'),
    ]

    operations = [
        migrations.AddField(
            model_name='scheduleconstraint',
            name='autocorrect',
            field=models.BooleanField(default=False, help_text='Should the student be enrolled automatically in something that satisfies this constraint, rather than being warned or blocked?'),
        ),
        #   Reverse is a noop: unmigrating drops the column anyway.
        migrations.RunPython(carry_over_autocorrect, migrations.RunPython.noop),
        #   on_failure stored Python source that was exec()'d on constraint
        #   failure.  The behaviour it implemented is now a boolean plus real
        #   code; see esp.program.models.autocorrect_schedule.
        migrations.RemoveField(
            model_name='scheduleconstraint',
            name='on_failure',
        ),
    ]
