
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

import logging
import os

from django.conf import settings
from django.core.management.base import BaseCommand

logger = logging.getLogger(__name__)

class Command(BaseCommand):
    """Create the compiled stylesheet if it is missing.

    Only a site with no theme gets one (stock Bootstrap). A selected theme is
    reported rather than reloaded, because reloading replaces its live image
    and script directories; run ``manage.py recompile_theme`` for that.
    """
    def handle(self, *args, **options):
        from esp.themes.controllers import ThemeController
        if settings.LOCAL_THEME:
            return
        tc = ThemeController()
        if os.path.exists(tc.css_filename):
            return
        theme_name = tc.get_current_theme()
        if theme_name in tc.get_theme_names():
            logger.warning("%s is missing for theme %r; run manage.py recompile_theme to rebuild it.",
                           tc.css_filename, theme_name)
            return
        tc.compile_default_css()
