#!/usr/bin/env python

import sys
import os
import fcntl
import logging
from io import open
logger = logging.getLogger('esp.dbmail_cron')   # __name__ is not very useful

import os.path
project = os.path.dirname(os.path.realpath(__file__))


def setup():
    """Configure the environment and Django when run as a cron script."""
    os.environ['DJANGO_SETTINGS_MODULE'] = 'esp.settings'

    # Path for ESP code
    sys.path.insert(0, project)

    # Check if a virtualenv has been installed and activated from elsewhere.
    # If this has happened, then the VIRTUAL_ENV environment variable should be
    # defined.
    # If the variable isn't defined, then activate our own virtualenv.
    if os.environ.get('VIRTUAL_ENV') is None:
        root = os.path.dirname(project)
        activate_this = os.path.join(root, 'env', 'bin', 'activate_this.py')
        with open(activate_this, "rb") as f:
            exec(compile(f.read(), activate_this, 'exec'), dict(__file__=activate_this))

    import django
    django.setup()


def main():
    """Process and send queued email while holding the cron lock.

    Call setup() first: esp.settings sets the per-site tempdir that holds the lock.
    """
    from esp.dbmail.cronmail import process_messages, send_email_requests

    # This import must be after the evaluation of the Django settings, because
    # esp.settings modifies tempfile to avoid collisions between sites.
    import tempfile

    logger.info('dbmail_cron: starting!')

    # lock to ensure only one cron instance runs at a time
    lock_file_path = os.path.join(tempfile.gettempdir(), 'espweb.dbmailcron.lock')
    lock_file_handle = open(lock_file_path, 'w')
    try:
        fcntl.lockf(lock_file_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except IOError:
        # another instance has the lock
        logger.info('dbmail_cron: exiting because another instance has the lock.')
        lock_file_handle.close()
        sys.exit(0)

    try:
        logger.info('dbmail_cron: beginning to process messages.')
        process_messages()
        logger.info('dbmail_cron: message processing complete; sending emails.')
        send_email_requests()
        logger.info('dbmail_cron: sent emails.')
    except Exception as e:
        logger.error('dbmail_cron: fatal error!')
        logger.exception(e)
    finally:
        # Release the lock when message sending is complete.
        fcntl.lockf(lock_file_handle, fcntl.LOCK_UN)
        lock_file_handle.close()

    logger.info('dbmail_cron: done.')


if __name__ == '__main__':
    setup()
    main()
