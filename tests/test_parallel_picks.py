"""Offline synthetic clips only. No game, credentials or recording backends."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from dnfmodel import picks as q
from dnfmodel.pick_frames import best_path, digest


def clip(file, scale):
    with av.open(str(file), mode="w") as dst:
        stream = dst.add_stream("mpeg4", rate=24)
        stream.codec_context.width = stream.codec_context.height = scale * 40
        stream.codec_context.pix_fmt = "yuv420p"
        for i in range(24):
            img = np.full((40,40,3),128,dtype="uint8")
            x = 5 + i//8*7
            img[10:30,x:x+10] = (201,33,50)
            rgb = img.repeat(scale,axis=0).repeat(scale,axis=1)
            for pkt in stream.encode(av.VideoFrame.from_ndarray(rgb, format="rgb24")):
                dst.mux(pkt)
        for pkt in stream.encode():
            dst.mux(pkt)


class Picks(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.p = p = Path(temp.name)
        self.folder = p/".picks"
        job = p/"job"
        job.mkdir()
        motion, video = p/"ctrl.mp4",p/"lane.mp4"
        clip(motion,3)
        clip(video,4)
        self.movie = video
        layout, stages = [], {}
        meta = p/"角色"/"任务"
        meta.mkdir(parents=True)
        self.src = p/"old"
        self.src.mkdir()
        for n in ["01","02","03"]:
            task = meta/(n+"走路.json")
            (meta/(n+".mp4")).write_bytes(motion.read_bytes())
            q.save(task, dict(role="角色", name=n+"走路", T=24, w=40,h=40, z=4,rz=3,
                              spans=[[11,0,8],[24,8,16],[23,16,24]],first=0,n=3,
                              org={str(s):[11,28] for s in [11,24,23]}, motion=n+".mp4"))
            layout.append(dict(id=n,task=digest(task),sha=digest(motion),task_path=str(task)))
            (self.src/(n+".mp4")).write_bytes(video.read_bytes())
            stages[n] = dict(task=digest(task),sha=digest(video),status="已拆待审",missing=[],border=4)
        spec = dict(project="角色",role="职业",group=["01","02","03"])
        q.save(job/"素材.json",dict(**spec,layout=layout))
        signed = dict(**spec, manifest=digest(job/"素材.json"),source=digest(video))
        q.save(self.src/"检查.json",dict(**signed,stages=stages))
        self.receipt = p/"b1"/"回片"/"j0001.json"
        self.receipt.parent.mkdir(parents=True)
        q.save(self.receipt, dict(**signed,job=str(job),video=str(video),code="j0001",split=str(self.src)))

    def test_unreachable_backtracking_and_absolute_t(self):
        self.assertEqual(best_path([[0,1,2],[3,4,5]]),[])
        self.assertEqual(best_path([[1,5,None,None,None,None],[None,None,None,None,1,2]]),[1,5])
        self.assertEqual(best_path([[None]*5]),[])

    def test_parallel_equivalent_and_idempotent(self):
        self.assertEqual(q.scan(self.p,workers=3)["results"],{"pending":3})
        rows = q.listing(self.folder)
        self.assertEqual(len(rows),3)
        proposals = [q.validate(self.folder,row) for row in rows]
        self.assertEqual(len({v["board_sha"] for v in proposals}),1)
        for prop in proposals:
            self.assertEqual([r["slot"] for r in prop["rows"]],[11,24,23])
            self.assertTrue(all(a["window"][0] <= a["t"] < a["window"][1] for a in prop["rows"]))
        self.assertEqual(q.scan(self.p,workers=1)["results"],{"reused":3})
        self.assertEqual(rows,q.listing(self.folder))

    def test_same_inbox_two_watchers(self):
        with ThreadPoolExecutor(2) as e:
            a,b=e.map(q.scan,[self.p,self.p])
        self.assertFalse(a["errors"] or b["errors"])
        self.assertEqual(a["results"].get("pending",0)+b["results"].get("pending",0),3)
        self.assertEqual(len(q.listing(self.folder)),3)

    def test_broken_middle_lane_and_resume(self):
        middle=self.src/"02.mp4"
        middle.write_bytes(b"short")
        self.assertEqual(q.scan(self.p)["results"],{"pending":2,"held":1})
        middle.write_bytes(self.movie.read_bytes())
        self.assertEqual(q.scan(self.p,retry=True)["results"],{"pending":1,"reused":2})
        middle.write_bytes(b"changed")
        self.assertTrue(q.scan(self.p)["errors"])
        bad = next(r for r in q.listing(self.folder) if r["stage"]=="02")
        self.assertTrue(bad["error"])
        self.assertFalse(q.claim(self.folder,"A","timing",bad["id"])["claimed"])
        middle.write_bytes(self.movie.read_bytes())
        self.assertEqual(q.scan(self.p)["results"],{"reused":3})
        self.assertTrue(q.claim(self.folder,"A","timing",bad["id"])["claimed"])

    def test_locked_assignees_and_proof_drift(self):
        q.scan(self.p)
        ident = q.listing(self.folder)[0]["id"]
        with ThreadPoolExecutor(3) as e:
            results=list(e.map(lambda a:q.claim(self.folder,a,"timing",ident),["A","B","C"]))
        self.assertEqual(sum(x["claimed"] for x in results),1)
        winner=next(x for x in results if x["claimed"])
        self.assertEqual(q.claim(self.folder,winner["agent"],"timing",ident)["claim"], winner["claim"])
        self.assertFalse(q.claim(self.folder,"G","gear",ident)["claimed"])
        proof = self.folder/ident/"timing.png"
        wrong = self.folder/q.listing(self.folder)[1]["id"]/"timing.png"
        with self.assertRaises(ValueError):
            q.submit(self.folder,winner["claim"],winner["agent"],"ok","wrong lane",wrong)
        with self.assertRaises(ValueError):
            q.submit(self.folder,winner["claim"],"other","ok","checked",proof)
        with self.assertRaises(ValueError):
            q.submit(self.folder,winner["claim"],winner["agent"],"ok","checked",proof,[12,11,15])
        q.submit(self.folder,winner["claim"],winner["agent"],"ok","checked",proof,[4,12,19])
        for role in ["gear","identity"]:
            got=q.claim(self.folder,role,role,ident)
            self.assertEqual(got["timing"]["times"],[4,12,19])
            report=proof
            if role=="gear":
                with self.assertRaises(ValueError):
                    q.submit(self.folder,got["claim"],role,"ok","bad proof",proof)
                report = self.p/"gear-test.json"
                boards={}
                for slot in [11,24,23]:
                    png = self.p/f"{slot:04d}.png"
                    png.write_bytes((self.folder/ident/"timing.png").read_bytes())
                    boards[png.name]=digest(png)
                q.save(report, dict(id=ident, revision=got["revision"], times=[4,12,19], weapons=["mock"],
                                    order=[11,24,23],boards=boards))
            else:
                with self.assertRaises(ValueError):
                    q.submit(self.folder,got["claim"],role,"ok","wrong lane",wrong)
                report=Path(q.identity(self.folder,ident)["proof"])
            q.submit(self.folder,got["claim"],role,"ok","seen",report)
        self.assertEqual([v["t"] for v in q.handoff(self.folder,ident)["selection"]],[4,12,19])
        proof.write_text("different","utf8")
        with self.assertRaises(ValueError):
            q.handoff(self.folder,ident)
        q.reopen(self.folder,ident,"new timeline")
        self.assertFalse(q.claim(self.folder,"G","gear",ident)["claimed"])

    def test_local_receipts_and_transfer(self):
        r=q.load(self.receipt)
        entry=q.load(Path(r["job"])/"素材.json")["layout"][0]
        self.receipt.unlink()
        path=self.p/"slots"/(hashlib.sha256("角色\n01".encode()).hexdigest()+".json")
        path.parent.mkdir()
        value=dict(project="角色",stage="01",owner="local",status="running",task=entry["task_path"],
                   ticket="verified",input_sha256="verified",task_sha=entry["task"],control_sha=entry["sha"],
                   video=r["video"],video_sha256=r["source"])
        q.save(path,value)
        self.assertEqual(q.scan(self.p)["results"],{})
        value["status"]="received"
        q.save(path,value)
        self.assertEqual(q.scan(self.p)["results"],{"pending":1})
        ident=q.listing(self.folder)[0]["id"]
        a=q.claim(self.folder,"A","timing",ident)
        with self.assertRaises(ValueError):
            q.transfer(self.folder,ident,"missing",self.movie)
        q.submit(self.folder,a["claim"],"A","rerecord","missing pose",self.movie)
        value["status"]="running"
        q.save(path,value)
        with self.assertRaises(ValueError):
            q.transfer(self.folder,ident,"missing",self.movie)
        self.assertTrue(path.exists())
        value["status"]="received"
        q.save(path,value)
        result=q.transfer(self.folder,ident,"missing",self.movie)
        self.assertEqual(q.load(result["archived"])["previous"],value)
        self.assertFalse(path.exists())
        self.assertTrue(self.movie.exists())

    def test_changed_original_or_manifest(self):
        self.movie.write_bytes(b"replacement")
        self.assertTrue(q.scan(self.p)["errors"])
        self.assertEqual(q.listing(self.folder),[])

    def test_bad_task_signature(self):
        task=self.p/"角色"/"任务"/"02走路.json"
        task.write_text("{}",encoding="utf8")
        self.assertEqual(q.scan(self.p)["results"],{"pending":2,"held":1})

    def test_recovery_preserves_other_lanes(self):
        p = self.src/"检查.json"
        manifest = q.load(p)
        dest = self.p/"replacement"
        dest.mkdir()
        q.save(dest/p.name,manifest)
        (dest/"02.mp4").write_bytes(self.movie.read_bytes())
        manifest["stages"]["02"]["status"]="待查"
        q.save(p,manifest)
        self.assertEqual(q.scan(self.p)["results"],{"pending":2,"held":1})
        fixed=q.load(dest/p.name)
        fixed["stages"]={"02":fixed["stages"]["02"]}
        q.save(dest/p.name,fixed)
        self.assertEqual(q.scan(self.p,retry=True,use_split=dest)["results"],{"pending":1})
        self.assertEqual(q.scan(self.p)["results"],{"reused":3})


if __name__ == "__main__":
    unittest.main()
