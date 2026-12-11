import sys

# pytuflow.project relies on string.Template.get_identifiers(), which requires Python 3.11+
collect_ignore_glob = ['test_*.py'] if sys.version_info < (3, 11) else []
