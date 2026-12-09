import multiprocessing as mp
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path
import tempfile
import unittest
from presence_gate.media_worker import media_worker, FRAME_BYTES
ROOT=Path(__file__).resolve().parents[1]

class MediaTests(unittest.TestCase):
    def test_all_frames_both_assets_and_loop_boundary(self):
        from PySide6.QtGui import QImageReader
        for name in ("sunny","rain"):
            path=ROOT/f"assets/weather/{name}.gif"
            reader=QImageReader(str(path))
            count=reader.imageCount()
            self.assertGreater(count,1)
            decoded=0
            while reader.canRead():
                frame=reader.read()
                self.assertFalse(frame.isNull(),reader.errorString())
                decoded+=1
            self.assertEqual(decoded,count)
            context=mp.get_context("spawn")
            parent,child=context.Pipe()
            shared=SharedMemory(create=True,size=FRAME_BYTES*2)
            process=context.Process(target=media_worker,args=(child,str(path),7,shared.name),daemon=True)
            try:
                process.start();child.close()
                for i in range(count+2):
                    self.assertTrue(parent.poll(10),"decoder timeout")
                    msg=parent.recv()
                    self.assertEqual(msg["kind"],"frame",msg)
                    self.assertEqual(msg["id"],7)
                    self.assertGreater(msg["delay"],0)
                    self.assertEqual(msg["slot"],i%2)
                    parent.send({"kind":"next" if i<count+1 else "stop"})
                process.join(3)
                self.assertFalse(process.is_alive())
                self.assertEqual(process.exitcode,0)
            finally:
                if process.is_alive():process.terminate();process.join(3)
                parent.close();shared.close();shared.unlink()
    def test_corrupt_asset_reports_error(self):
        context=mp.get_context("spawn")
        shared=SharedMemory(create=True,size=FRAME_BYTES*2)
        parent,child=context.Pipe()
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"bad.gif";path.write_bytes(b"GIF89a invalid")
            process=context.Process(target=media_worker,args=(child,str(path),8,shared.name),daemon=True)
            try:
                process.start();child.close()
                self.assertTrue(parent.poll(10))
                self.assertEqual(parent.recv()["kind"],"media_error")
                process.join(3)
                self.assertEqual(process.exitcode,0)
            finally:
                if process.is_alive():process.terminate();process.join(3)
                parent.close();shared.close();shared.unlink()

if __name__=="__main__":unittest.main()
