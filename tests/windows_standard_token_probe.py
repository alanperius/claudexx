"""Inject errors only into the isolated Windows fixture launcher."""

from contextlib import nullcontext
import ctypes
from pathlib import Path
import unittest
from unittest.mock import patch

import windows_standard_token as fixture


class FixtureCleanup(unittest.TestCase):
    def test_restore_failure_still_closes_the_new_desktop_and_station(self):
        def station_call(handle):
            if handle == 1:
                ctypes.set_last_error(5)
                return False
            return True

        with (patch.object(fixture, "current_station", return_value=1),
              patch.object(fixture, "current_desktop", return_value=2),
              patch.object(fixture, "ui_attributes", return_value=nullcontext(None)),
              patch.object(fixture, "set_station", side_effect=station_call),
              patch.object(fixture, "create_station", return_value=3),
              patch.object(fixture, "create_desktop", return_value=4),
              patch.object(fixture, "close_station", return_value=True) as station,
              patch.object(fixture, "close_desktop", return_value=True) as desktop):
            with self.assertRaises(PermissionError) as error, fixture.fixture_desktop():
                self.fail("No test process should be launched after restore fails")
        self.assertEqual(error.exception.winerror, 5)
        desktop.assert_called_once_with(4)
        station.assert_called_once_with(3)

    def test_wait_failure_stops_only_the_created_child(self):
        def create(*arguments):
            process = ctypes.cast(arguments[-1], ctypes.POINTER(fixture.ProcessInfo)).contents
            process.thread, process.process = 13, 17
            return True

        def wait(handle, timeout):
            self.assertEqual(handle, 17)
            if timeout == 5000:
                return fixture.WAIT_OBJECT_0
            if timeout == 0:
                return fixture.WAIT_TIMEOUT
            ctypes.set_last_error(6)
            return 0xFFFFFFFF

        with (patch.object(fixture, "fixture_desktop", return_value=nullcontext("synthetic")),
              patch.object(fixture, "standard_token", return_value=nullcontext(11)),
              patch.object(fixture, "child_environment", return_value=None),
              patch.object(fixture, "create", side_effect=create),
              patch.object(fixture, "wait", side_effect=wait),
              patch.object(fixture, "terminate", return_value=True) as terminate,
              patch.object(fixture.win, "close_handle", return_value=True) as close):
            with self.assertRaises(OSError) as error:
                fixture.run_fixture(Path(__file__), [])
        self.assertEqual(error.exception.winerror, 6)
        terminate.assert_called_once_with(17, 1)
        self.assertEqual([call.args for call in close.call_args_list], [(13,), (17,)])


if __name__ == "__main__":
    unittest.main()
