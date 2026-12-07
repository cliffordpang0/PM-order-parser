"""Benchmark status reads must never signal or terminate a Windows process."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import benchmark_jobs
from parser import write_json

class BenchmarkStatusTests(unittest.TestCase):
    def test_live_process_check_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            lock=Path(folder)/'lock.json'
            write_json(lock,{'pid':os.getpid()})
            with patch.object(benchmark_jobs,'LOCK',lock):
                if os.name=='nt':
                    with patch.object(benchmark_jobs.os,'kill',side_effect=AssertionError('Windows process checks must not send signals')):
                        self.assertTrue(benchmark_jobs.benchmark_running())
                        self.assertTrue(benchmark_jobs.benchmark_running())
                else:
                    self.assertTrue(benchmark_jobs.benchmark_running())

    def test_missing_or_invalid_lock_is_not_active(self):
        with tempfile.TemporaryDirectory() as folder:
            lock=Path(folder)/'lock.json'
            with patch.object(benchmark_jobs,'LOCK',lock):
                self.assertFalse(benchmark_jobs.benchmark_running())
                for pid in (-1,'not a PID',None):
                    write_json(lock,{'pid':pid})
                    self.assertFalse(benchmark_jobs.benchmark_running())

if __name__=='__main__':
    unittest.main()
