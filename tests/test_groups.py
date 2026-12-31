import unittest
from concurrent.futures import ThreadPoolExecutor
import api
import storage


class Groups(unittest.TestCase):
    setUp = api.TestTravel.setUp
    login = api.TestTravel.login

    def signup(self, c, n):
        c.post(
            "/api/auth",
            json=dict(
                register=True, email=f"guest{n}@example.org", password=self.password
            ),
        ).raise_for_status()

    def test_thread(self):
        def send(who, action, **d):
            return who.post("/api/groups", json=dict(action=action, **d))

        self.signup(self.guest, 1)
        self.signup(self.other, 2)
        g = send(self.manager, "create", tours=[self.t["id"]]).json()
        t = send(self.manager, "invite", **g, revision=1).json()["ticket"]
        send(self.guest, "join", ticket=t).raise_for_status()
        send(
            self.manager, "plan", **g, vote=self.t["id"], comment="Идём?", revision=3
        ).raise_for_status()
        read = lambda: self.manager.get("/api/groups").json()[0]["members"][0]
        msg = dict(**g, revision=4, comment="Да", member=read()["id"])
        self.assertEqual(send(self.other, "reply", **msg).status_code, 403)
        send(self.guest, "reply", **msg).raise_for_status()
        self.assertEqual(read()["plan"]["replies"][0]["comment"], "Да")
        send(self.guest, "leave", **g, revision=5).raise_for_status()
        self.assertEqual(read()["plan"]["replies"], [])

    def test_ticket_expiry(self):
        self.signup(self.guest, 1)
        self.signup(self.other, 2)

        def post(user, action, **items):
            return user.post("/api/groups", json=dict(action=action, **items))

        created = (
            post(self.guest, "create", tours=[self.t["id"]]).raise_for_status().json()
        )
        ticket = (
            post(self.guest, "invite", **created, revision=1)
            .raise_for_status()
            .json()["ticket"]
        )
        with storage.db(True) as con:
            con.execute("UPDATE trip_members SET until=0 WHERE ticket IS NOT NULL")
        self.assertEqual(post(self.other, "join", ticket=ticket).status_code, 409)
        with storage.db(True) as con:
            con.execute("UPDATE trip_groups SET expires=0")
        self.assertEqual(self.guest.get("/api/groups").json(), [])
        self.assertEqual(
            post(self.guest, "invite", **created, revision=2).status_code, 403
        )

    def test_privacy_tally_and_revoke(self):
        def post(c, action, **args):
            return c.post("/api/groups", json=dict(action=action, **args))

        self.assertEqual(self.guest.get("/api/groups").status_code, 401)
        self.signup(self.guest, 1)
        self.signup(self.other, 2)
        tour = self.t["id"]
        g = post(self.manager, "create", tours=[tour]).raise_for_status().json()
        token = (
            post(self.manager, "invite", **g, revision=1)
            .raise_for_status()
            .json()["ticket"]
        )

        def join(c):
            return post(c, "join", ticket=token).status_code

        with ThreadPoolExecutor(2) as ex:
            statuses = list(ex.map(join, [self.guest, self.other]))
        self.assertEqual(sorted(statuses), [200, 409])
        member = [self.guest, self.other][statuses.index(200)]
        read = lambda: member.get("/api/groups").raise_for_status().json()[0]
        current = read()
        self.assertNotIn("@example.org", str(current))
        self.assertNotIn(token, str(current))
        self.assertEqual(post(member, "invite", **g, revision=3).status_code, 403)
        v = dict(vote=tour, first=self.t["dates"][0], last="2099-12-30")
        self.assertEqual(post(member, "plan", **g, revision=1, **v).status_code, 409)
        self.assertEqual(
            post(
                member, "plan", **g, revision=3, stop=91, comment="bad", **v
            ).status_code,
            409,
        )
        post(
            member,
            "plan",
            **g,
            revision=3,
            comment="Давайте к музею",
            pace="calm",
            arrive="2028-03-01T17:00:00+05:00",
            **v,
        ).raise_for_status()
        post(
            self.manager,
            "plan",
            **g,
            revision=4,
            pace="active",
            equipment="Аптечка",
            arrive="2028-03-01T16:00:00+03:00",
            **v,
        ).raise_for_status()
        current = read()
        self.assertTrue(current["conflict"])
        self.assertTrue(current["meeting"].endswith("+03:00"))
        self.assertTrue(current["common"][str(tour)])
        self.assertIsNone(current["votes"])
        self.assertNotIn("vote", current["members"][0]["plan"])
        mid = current["members"][1]["id"]
        post(self.manager, "decide", **g, revision=5, vote=tour).raise_for_status()
        self.assertEqual(read()["votes"][str(tour)], 2)
        self.assertNotIn("музею", str(read()["decision"]))
        self.assertEqual(post(member, "plan", **g, revision=6, **v).status_code, 409)
        post(self.manager, "revoke", **g, revision=6, member=mid).raise_for_status()
        self.assertEqual(member.get("/api/groups").json(), [])
        self.assertEqual(join(member), 409)
        self.assertEqual(
            self.manager.get("/api/groups").json()[0]["votes"][str(tour)], 2
        )
        post(self.manager, "delete", **g, revision=7).raise_for_status()
        with storage.db() as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM trip_members").fetchone()[0], 0
            )


if __name__ == "__main__":
    unittest.main()
