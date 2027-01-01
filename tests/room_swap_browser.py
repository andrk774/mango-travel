"""Two independent guest cookies and a staff account on a loopback demo instance."""
import os
import secrets
from agency_browser import main
from playwright.sync_api import expect, sync_playwright


def check(url, password, tmp):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM"))
        staff, one, two = [browser.new_page(locale="ru-RU", viewport=dict(width=w,height=822))
                           for w in (1180,360,390)]
        errors = []
        for page in (staff,one,two):
            page.set_default_timeout(6500)
            page.on("pageerror",lambda e:errors.append(str(e)))

        def post(page, path, **data):
            response = page.request.post(url+"/api/"+path,data=data,headers={"X-Mango":"1"})
            assert response.ok,response.text()
            return response.json()

        post(staff,"auth",email="ops@example.org",password=password)
        tour = one.request.get(url+"/api/home").json()["tours"][0]
        codes = []
        for page, name in [(one,"Анна"),(two,"Ольга")]:
            code = post(page,"orders",tour_id=tour["id"],version=tour["version"],
                        people=1,start=tour["dates"][0],name=name,phone="+70000000000",
                        consent=True,key=secrets.token_hex(16))["code"]
            post(staff,"orders/"+code+"/change",state="confirmed",version=1)
            codes.append(code)

        def panel(page):
            page.goto(url+("/admin" if page==staff else "/account"))
            page.locator("[data-a=roomOverview]").click()
            return page.locator("#room-panel")

        screen=panel(staff)
        for code, number in zip(codes,("A101","B212")):
            assignment=screen.locator("form[data-swap=assign]").filter(has=staff.locator(f'input[value="{code}"]'))
            assignment.locator("[name=room]").fill(number)
            if code == codes[1]:
                assignment.locator("select").select_option(label="Люкс")
            assignment.locator("[type=submit]").click()
            expect(assignment).to_have_count(0)

        def offer():
            proposal=screen.locator("[data-swap=propose]")
            proposal.locator("[name=a]").select_option(codes[0])
            proposal.locator("[name=b]").select_option(codes[1])
            proposal.locator("[type=submit]").click()
            expect(screen.locator("[data-room=approve]")).to_be_disabled()

        offer()
        mine, other = panel(one), panel(two)
        expect(mine).not_to_contain_text(codes[1])
        expect(mine).not_to_contain_text("B212")
        expect(mine).to_contain_text("Люкс")
        mine.locator("[data-room=yes]").click()
        expect(mine).to_contain_text("Вы согласились")
        other.locator("[data-room=no]").click()
        expect(other).to_contain_text("Обмен отклонён")
        mine.locator("[data-room=refresh]").click()
        expect(mine).to_contain_text("Обмен отклонён")
        expect(mine).to_contain_text("A101")
        expect(other).to_contain_text("B212")
        screen.locator("[data-room=refresh]").click()
        offer()
        for current in (mine,other):
            current.locator("[data-room=refresh]").click()
            current.locator("[data-room=yes]").click()
            expect(current).to_contain_text("Вы согласились")
        screen.locator("[data-room=refresh]").click()
        screen.locator("[data-room=approve]").click()
        expect(screen).to_contain_text("Обмен подтверждён")
        for current, number in ((mine,"B212"),(other,"A101")):
            current.locator("[data-room=refresh]").click()
            expect(current).to_contain_text(number)
            assert current.evaluate("p=>p.scrollWidth<=p.clientWidth+1")
        assert not errors,errors
        browser.close()


if __name__ == "__main__":
    main(check)
    print("PASS assignment, guest privacy, refusal, approval and mobile layouts")
