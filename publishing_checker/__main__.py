import sys

if sys.version_info < (3, 10):
    sys.exit("publishing-checker needs Python 3.10 or newer (this is Python %d.%d)." % sys.version_info[:2])

from .cli import main  # noqa: E402

sys.exit(main())
