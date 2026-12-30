from unittest import mock

from django.test import SimpleTestCase

from esp.utils.management.commands import update


class UpdateCommandTest(SimpleTestCase):

    @mock.patch.dict('os.environ', {'SUDO_USER': ''})
    @mock.patch.object(update, 'Path')
    @mock.patch.object(update, 'call_command')
    def test_flushes_cache_between_migrate_and_recompile_theme(self, call_command, path):
        update.Command().handle()
        commands = [c.args[0] for c in call_command.call_args_list]
        self.assertLess(commands.index('migrate'), commands.index('flushcache'))
        self.assertLess(commands.index('flushcache'), commands.index('recompile_theme'))
        self.assertEqual(commands[-1], 'flushcache')
