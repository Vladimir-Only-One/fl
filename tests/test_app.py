import os
import tempfile
from pathlib import Path
import unittest

_temp = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(_temp.name)/"test.sqlite3")
os.environ["APP_ENV"] = "development"
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base, engine, Session
from app.seed import seed
from app.admin import import_orders, demo_data
from app.worker import run_one
import json

class ApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.create_all(engine)
        with Session() as db: seed(db)
        path=Path(_temp.name)/"demo.json"
        path.write_text(json.dumps(demo_data()),encoding="utf-8")
        with Session() as db: import_orders(db,path)

    def test_workflow(self):
        headers={"X-Requested-With":"XMLHttpRequest"}
        a,b=TestClient(app),TestClient(app)
        def register(client,email):
            r=client.post("/api/register",headers=headers,json={"email":email,"password":"password123"})
            self.assertEqual(r.status_code,200,r.text)
            return {**headers,"X-CSRF-Token":r.json()["csrf"]}
        ha=register(a,"first@example.com")
        hb=register(b,"second@example.com")
        self.assertEqual(a.post("/api/searches",json={"name":"x"}).status_code,403)
        payload={"name":"Сайты","categories":[1],"subcategories":[],"budget_min":15000,"budget_max":30000}
        r=a.post("/api/searches",headers=ha,json=payload)
        self.assertEqual(r.status_code,200,r.text)
        sid=r.json()["id"]
        self.assertEqual(b.get(f"/api/searches/{sid}/results").status_code,404)
        self.assertEqual(b.get(f"/api/searches/{sid}/export").status_code,404)
        self.assertEqual(b.delete(f"/api/searches/{sid}",headers=hb).status_code,404)
        data=a.get(f"/api/searches/{sid}/results").json()
        self.assertEqual(data["total"],2)
        oid=data["items"][0]["id"]
        self.assertEqual(b.put(f"/api/searches/{sid}/orders/{oid}/flags",headers=hb,json={"interesting":True}).status_code,404)
        r=a.put(f"/api/searches/{sid}/orders/{oid}/flags",headers=ha,json={"interesting":True,"note":"=test"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(a.get(f"/api/searches/{sid}/results?interesting=true").json()["total"],1)
        csv=a.get(f"/api/searches/{sid}/export")
        self.assertEqual(csv.status_code,200)
        self.assertIn("'=test",csv.text)
        r=a.put(f"/api/searches/{sid}",headers=ha,json={**payload,"subcategories":[999999]})
        self.assertEqual(r.status_code,422)
        r=a.put(f"/api/searches/{sid}",headers=ha,json={**payload,"budget_min":50000})
        self.assertEqual(r.status_code,422)
        r=a.put(f"/api/searches/{sid}",headers=ha,json={**payload,"budget_max":50000})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(a.get(f"/api/searches/{sid}/results?interesting=true").json()["total"],1)
        self.assertEqual(a.post(f"/api/searches/{sid}/refresh",headers=ha).status_code,200)
        self.assertTrue(run_one())
        self.assertEqual(a.get(f"/api/searches/{sid}/status").json()["search"]["job"],"done")
        self.assertEqual(a.post("/api/logout",headers=ha).status_code,200)
        self.assertEqual(a.get("/api/me").status_code,401)
        r=a.post("/api/login",headers=headers,json={"email":"FIRST@example.com","password":"password123"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(a.get(f"/api/searches/{sid}/results?interesting=true").json()["total"],1)

    @classmethod
    def tearDownClass(cls):
        engine.dispose()
        _temp.cleanup()

if __name__=="__main__": unittest.main()
