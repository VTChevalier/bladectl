"""Import contract for the package."""

import unittest

import bladectl


class PackageTest(unittest.TestCase):
    """Protects the importable package on the runtime floor."""

    def test_package_has_docstring(self):
        self.assertTrue(bladectl.__doc__)


if __name__ == "__main__":
    unittest.main()
