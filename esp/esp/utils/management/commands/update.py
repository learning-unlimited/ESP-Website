
__author__    = "Individual contributors (see AUTHORS file)"
__date__      = "$DATE$"
__rev__       = "$REV$"
__license__   = "AGPL v.3"
__copyright__ = """
This file is part of the ESP Web Site
Copyright (c) 2014 by the individual contributors
  (see AUTHORS file)

The ESP Web Site is free software; you can redistribute it and/or
modify it under the terms of the GNU Affero General Public License
as published by the Free Software Foundation; either version 3
of the License, or (at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU Affero General Public License for more details.

You should have received a copy of the GNU Affero General Public
License along with this program; if not, write to the Free Software
Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301, USA.

Contact information:
MIT Educational Studies Program
  84 Massachusetts Ave W20-467, Cambridge, MA 02139
  Phone: 617-253-4882
  Email: esp-webmasters@mit.edu
Learning Unlimited, Inc.
  527 Franklin St, Cambridge, MA 02139
  Phone: 617-379-0178
  Email: web-team@learningu.org
"""

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.conf import settings
from pathlib import Path

import os

class Command(BaseCommand):
    """Update the site.

    - Clean out old .pyc files.
    - Perform database migrations.
    - Install initial data (happens automatically after running migrations).
    - Collect static files.
    - Clear memcache, so the theme recompile doesn't read pre-migration values.
    - Recompile the theme.
    - Clear memcache again.
    """
    def handle(self, *args, **options):
        default_options = {
            'verbosity': 1,
            'interactive': False,
            'clear': True,
            'no_input': False
        }
        default_options.update(options)
        options = default_options

        root = os.path.dirname(os.path.abspath(settings.BASE_DIR))
        file = os.path.join(root, 'esp.wsgi')

        user = os.getenv('USER')
        sudo_user = os.getenv('SUDO_USER')
        # If sudo, we are probably on the live server,
        # so we always want to use www-data
        if sudo_user:
            if user != "www-data":
                raise Exception("Looks like you tried to run this with sudo but without '-u www-data'. Please try again!")
            elif not os.access(file, os.W_OK):
                raise Exception("www-data doesn't have write access for esp.wsgi. Please fix this with chown, then try again!")
        verbosity = options["verbosity"]
        interactive = options["interactive"]
        call_command('clean_pyc', verbosity = verbosity)
        call_command('migrate', verbosity = verbosity, interactive = interactive)
        call_command('collectstatic', clear = options["clear"], no_input = options["no_input"], verbosity = verbosity)
        # Data migrations save through historical models, which don't invalidate
        # cached Tags; recompile_theme would otherwise write stale values back.
        call_command('flushcache', verbosity = verbosity)
        call_command('recompile_theme', verbosity = verbosity)
        call_command('flushcache', verbosity = verbosity)
        Path(file).touch()
