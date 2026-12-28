#!/usr/bin/env python3
"""Build a self-contained, animated GitHub profile from publicly visible data.

No third-party stats services, no embedded JavaScript, and no stored credentials.
Runs locally and in GitHub Actions. If a fetch fails, existing assets are retained.
"""
from __future__ import annotations
import io
import json
import math
import os
import re
import sys
import textwrap
import urllib.parse
import urllib.request
import urllib.error
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from PIL import Image, ImageEnhance, ImageOps

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
USER = "ammaryasir64"
TOKEN = os.getenv("GITHUB_TOKEN", "")
API = "https://api.github.com"
FONT = "ui-monospace, SFMono-Regular, Consolas, Liberation Mono, monospace"
DISPLAY = "Ammar Yasir"

THEMES = {
    "dark": {"bg":"#09090d","panel":"#19171c","line":"#352a32","text":"#f6edf0","muted":"#b9a6ae","red":"#ff383e","hot":"#ff8a75","dim":"#60232d","low":"#261c22","levels":["#251d24","#56272f","#a03742","#de454e","#ff796f"]},
    "light": {"bg":"#fff9f7","panel":"#f8eeeb","line":"#e8c9c7","text":"#30212a","muted":"#77565c","red":"#bc2436","hot":"#d94c4c","dim":"#d9a3a4","low":"#f0dedc","levels":["#efddda","#e6aeae","#d66b70","#bf3948","#9d1b31"]},
}

PIXEL_FONT = {
    "Y":["10001","10001","01010","00100","00100","00100","00100"],
    "S":["01111","10000","10000","01110","00001","00001","11110"],
    "A":["01110","11011","10001","11111","10001","10001","10001"],
    "B":["11110","10001","10001","11110","10001","10001","11110"],
    "D":["11110","10001","10001","10001","10001","10001","11110"],
    "U":["10001","10001","10001","10001","10001","10001","01110"],
    "L":["10000","10000","10000","10000","10000","10000","11111"],
    "H":["10001","10001","10001","11111","10001","10001","10001"],
    "I":["11111","00100","00100","00100","00100","00100","11111"],
    "M":["10001","11011","10101","10101","10001","10001","10001"],
    "R":["11110","10001","10001","11110","10100","10010","10001"],
    "N":["10001","11001","10101","10011","10001","10001","10001"],
}

def request(url, data=None, authenticate=True):
    headers = {"User-Agent": f"{USER}-profile-generator", "Accept": "application/vnd.github+json"}
    if urllib.parse.urlsplit(url).hostname == "api.github.com":
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        if TOKEN and authenticate:
            headers["Authorization"] = "Bearer " + TOKEN
        if data is not None:
            headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if TOKEN and authenticate and data is None and urllib.parse.urlsplit(url).hostname == "api.github.com" and exc.code in (401,403,404):
            return request(url, authenticate=False)
        raise

def api(path):
    return json.loads(request(API + path))

def all_repos():
    ret = []
    for page in range(1, 101):
        items = api(f"/users/{USER}/repos?per_page=100&type=owner&page={page}&sort=pushed")
        ret.extend(items)
        if len(items) < 100:
            break
    return [r for r in ret if not r.get("fork") and not r.get("private") and r["name"].casefold() != USER.casefold()]

class ContributionParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.days = {}
        self.total = None
        self.heading = False
        self.heading_text = ""
        self.tip = None
        self.tip_text = ""
        self.ids = {}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "td" and a.get("data-date") and a.get("data-level"):
            d = a["data-date"]
            self.days[d] = {"date":d,"level":int(a["data-level"]),"count":None}
            if a.get("id"):
                self.ids[a["id"]] = d
        if tag == "h2" and a.get("id") == "js-contribution-activity-description":
            self.heading = True
        if tag == "tool-tip" and a.get("for") in self.ids:
            self.tip = self.ids[a["for"]]
            self.tip_text = ""
    def handle_data(self, data):
        if self.heading:
            self.heading_text += data
        if self.tip:
            self.tip_text += data
    def handle_endtag(self, tag):
        if tag == "h2" and self.heading:
            m = re.search(r"([\d,]+)\s+contribution", self.heading_text)
            if m: self.total = int(m.group(1).replace(",",""))
            self.heading = False
        if tag == "tool-tip" and self.tip:
            m = re.search(r"([\d,]+)\s+contribution", self.tip_text)
            self.days[self.tip]["count"] = int(m.group(1).replace(",","")) if m else (0 if "No contributions" in self.tip_text else None)
            self.tip = None

def contributions():
    if TOKEN:
        query = """query($login:String!) {
          user(login:$login) {
            contributionsCollection {
              contributionCalendar {
                totalContributions
                weeks { contributionDays { date contributionCount contributionLevel } }
              }
            }
          }
        }"""
        try:
            obj = json.loads(request(API+"/graphql", {"query":query, "variables":{"login":USER}}))
            cal = obj["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            scale = {"NONE":0,"FIRST_QUARTILE":1,"SECOND_QUARTILE":2,"THIRD_QUARTILE":3,"FOURTH_QUARTILE":4}
            days = [{"date":d["date"],"count":d["contributionCount"],"level":scale[d["contributionLevel"]]} for w in cal["weeks"] for d in w["contributionDays"]]
            if days: return cal["totalContributions"], sorted(days,key=lambda x:x["date"])
        except Exception as e:
            print("GraphQL contribution calendar unavailable; trying public profile:", type(e).__name__)
    parser = ContributionParser()
    parser.feed(request("https://github.com/users/"+USER+"/contributions").decode())
    if not parser.days:
        raise RuntimeError("GitHub contribution calendar could not be read")
    days = sorted(parser.days.values(), key=lambda d:d["date"])
    total = parser.total
    if total is None and all(d["count"] is not None for d in days):
        total = sum(d["count"] for d in days)
    if total is None:
        raise RuntimeError("Contribution total not available")
    return total, days

def rect(x,y,w,h,fill,rx=0,more=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" {more}/>'

def txt(x,y,s,size=15,fill="#fff",weight=400,more=""):
    return f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" fill="{fill}" {more}>{escape(str(s))}</text>'

def line(x1,y1,x2,y2,stroke,more=""):
    return f'<path d="M{x1} {y1}H{x2}" stroke="{stroke}" fill="none" {more}/>' if y1==y2 else f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{stroke}" fill="none" {more}/>'

def svg(t,height,label,body):
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{height}" viewBox="0 0 900 {height}" role="img" aria-label="{escape(label)}">
<title>{escape(label)}</title>
<style>
  .signal {{ animation: signal 5.6s ease-in-out infinite; }}
  .scan {{ animation: scan 6s ease-in-out infinite; }}
  .intro {{ animation: intro .85s ease-out both; }}
  .a0 {{ animation: build .55s .05s ease-out both; }}
  .a1 {{ animation: build .55s .17s ease-out both; }}
  .a2 {{ animation: build .55s .29s ease-out both; }}
  .a3 {{ animation: build .55s .41s ease-out both; }}
  .a4 {{ animation: build .55s .53s ease-out both; }}
  .a5 {{ animation: build .55s .65s ease-out both; }}
  @keyframes signal {{ 0%,100% {{ opacity:.65 }} 50% {{ opacity:1 }} }}
  @keyframes scan {{ 0% {{transform:translateY(0);opacity:0}} 13% {{opacity:.72}} 75% {{opacity:.72}} 90%,100% {{transform:translateY(195px);opacity:0}} }}
  @keyframes build {{ from {{opacity:.18}} to {{opacity:1}} }}
  @keyframes intro {{ from {{opacity:.35;transform:translateY(5px)}} to {{opacity:1;transform:translateY(0)}} }}
  @media (prefers-reduced-motion: reduce) {{ .signal,.scan,.intro,.a0,.a1,.a2,.a3,.a4,.a5 {{animation:none}} .scan {{opacity:0}} }}
</style>
{rect(.5,.5,899,height-1,t["bg"],15,f'stroke="{t["line"]}"')}
{body}
</svg>'''

def pixels(name,x,y,scale,t):
    out = []
    for i,c in enumerate(name):
        for r,row in enumerate(PIXEL_FONT[c]):
            for col,v in enumerate(row):
                if v == "1":
                    out.append(rect(x+(i*6+col)*scale,y+r*scale,scale-1.4,scale-1.4,t["red"],1.1,f'class="a{(i+r)%6}"'))
    return "".join(out)

def header(x,y,n,label,t):
    return rect(x,y-12,5,15,t["red"],2)+txt(x+15,y,label,19,t["text"],700)+txt(870,y,n,12,t["muted"],400,'text-anchor="end"')

def hero(d,t):
    import re
    red,ink,sub=t['red'],t['text'],t['muted']
    import base64
    src=base64.b64encode((ASSETS/'robot.png').read_bytes()).decode()
    photo=f'<image xmlns:xlink="http://www.w3.org/1999/xlink" x="632" y="73" width="240" height="240" xlink:href="data:image/png;base64,{src}" class="intro"/>'
    for i in range(16):
        photo+=f'<rect x="{632+i*15}" y="73" width="15" height="240" fill="{t["bg"]}" style="animation:unveil .45s {i*.055}s both" opacity="0"/>'
    photo+='<style>@keyframes unveil{from{opacity:1}to{opacity:0}}@media(prefers-reduced-motion:reduce){rect{animation:none!important}}</style>'
    b=header(28,34,'','profile',t)+txt(870,34,'@'+USER,15,sub,500,'text-anchor="end"')
    b+='<g transform="translate(-613 -20)">'+photo+'</g>'
    b+=pixels('AMMAR',282,56,14,t)+pixels('YASIR',282,165,14,t)
    def light(m):
        x,y=map(float,m.groups()[:2])
        delay=(x-282)*.002+y*.001 if 'rx="1.1"' in m[0] else .002*y
        delay+=((x*37+y*13)%47)/65
        return m[0].split('class=')[0]+f'class="led" style="animation-delay:{delay:.2f}s"/>'
    b=re.sub(r'<rect x="([.0-9]+)" y="([.0-9]+)" [^>]*class="a[0-5]"/>',light,b)
    b+='<style>@media (prefers-reduced-motion:no-preference){.led{animation:ignite .62s both}@keyframes ignite{0%{opacity:.03}45%{opacity:1;fill:#ff9999}100%{opacity:1}}}</style>'
    b+=txt(282,289,'Artificial Intelligence  /  Machine Learning',20,ink,600,'class="intro"')
    b+=txt(282,315,'Python  •  Air quality in Pakistan',17,sub)
    b+=line(28,332,870,332,t['line'])+txt(29,372,'■  about   /   git log --oneline',17,red,600)
    b+=line(36,407,36,487,red)
    for i,(key,val) in enumerate([('HEAD → main','I study air quality across 8 Pakistani cities.'),('ETL','I store OpenWeather readings in Supabase.'),('data','I use Streamlit to compare pollution trends.')]):
        y=413+i*40
        b+=f'<g class="a{i+2}">'+rect(30,y-11,12,12,red,2)+txt(60,y,key,16,red,600)+txt(222,y,val,17,ink)+'</g>'
    b+=txt(29,547,'■  tools & methods',17,red,600)
    for i,(s,color) in enumerate(zip(['Python','Supabase','Streamlit','OpenWeather','EDA'],['#ad76df','#ef5561','#ff764b','#e3bc37','#4b99ef'])):
        x=29+171*i
        b+=f'<g class="a{i+1}">'+rect(x,569,156,49,t['panel'],7)+rect(x+13,588,11,11,color,2)+txt(x+34,600,s,16,ink,600)+'</g>'
    return svg(t,646,'Ammar Yasir • Artificial Intelligence and Machine Learning',b)

def activity(d,t):
    b=[header(28,37,"PUBLIC PROFILE","GitHub activity",t),line(28,55,872,55,t["line"])]
    run=best=0
    for day in d["days"]:
        run=run+1 if day["level"] else 0
        best=max(run,best)
    stats=[(d["total"],"Contributions · past year"),(len(d["repos"]),"Public projects"),(run,"Streak at last date"),(best,"Best streak · days")]
    for i,(v,label) in enumerate(stats):
        x=28+i*216
        b.extend([rect(x,71,198,78,t["panel"],8,f'stroke="{t["line"]}"'),txt(x+13,109,f"{v}",29,t["red"],700,'class="intro"'),txt(x+13,132,label,11.2,t["muted"],500)])
    if not d["days"]: return svg(t,172,"GitHub activity", "".join(b))
    b.append(txt(28,180,"CONTRIBUTION CALENDAR",12,t["muted"],700))
    b.append(txt(872,180,"Past 12 months",12,t["muted"],400,'text-anchor="end"'))
    ds=d["days"]
    first=date.fromisoformat(ds[0]["date"])
    start=first-timedelta(days=(first.weekday()+1)%7)
    last=date.fromisoformat(ds[-1]["date"])
    weeks=((last-start).days//7)+1
    step=min(14.6,799/max(weeks,1))
    prev_month=None
    for w in range(weeks):
        dt=start+timedelta(days=w*7+3)
        if dt.month!=prev_month:
            # Skip very short first month fragments so adjacent labels do not collide.
            if w==0 and (dt+timedelta(days=14)).month!=dt.month:
                prev_month=dt.month
                continue
            b.append(txt(round(67+w*step,2),199,dt.strftime("%b"),10.4,t["muted"]))
            prev_month=dt.month
    for row,lab in [(1,"Mon"),(3,"Wed"),(5,"Fri")]:
        b.append(txt(28,219+row*13,lab,10.2,t["muted"]))
    for day in ds:
        dt=date.fromisoformat(day["date"])
        offset=(dt-start).days
        w,r=divmod(offset,7)
        level=max(0,min(4,day["level"]))
        count=day["count"]
        tip=dt.isoformat()+": "+(str(count)+" contributions" if count is not None else "contribution level "+str(level))
        rr=rect(round(67+w*step,2),207+r*13,round(step-2.3,2),11.5,t["levels"][level],1.8,f'class="a{w%6}"' if level else "")
        b.append(f'<g><title>{escape(tip)}</title>{rr}</g>')
    b.append(txt(718,318,"Less",10.5,t["muted"]))
    for i,c in enumerate(t["levels"]): b.append(rect(751+i*15,309,12,12,c,2))
    b.append(txt(830,318,"More",10.5,t["muted"]))
    from collections import Counter
    langs=Counter(r.get('language') or 'Other' for r in d['repos'])
    b.append(txt(28,319,ds[-1]['date'],13,t['muted']))
    b.append(txt(28,368,'WEEKLY CONTRIBUTIONS',15,t['text'],600))
    b.append(txt(527,368,'PRIMARY LANGUAGE BY REPO',15,t['text'],600))
    vals=[sum((v['count'] or 0) for v in ds[-56+i*7:][:7]) for i in range(8)]
    for i,v in enumerate(vals):
        x=30+57*i
        h=max(2,round(83*v/max(1,max(vals))))
        b.extend([rect(x,489-h,38,h,t['red'] if v else t['line'],2,f'class="a{i%6}"'),txt(x+6,481-h,str(v),14,t['text']),txt(x,512,ds[-56+i*7]['date'][5:],13,t['muted'])])
    for i,(k,v) in enumerate(langs.most_common(3)):
        y=397+i*48
        b.extend([txt(527,y,k[:22],16,t['text']),txt(864,y,f'{v}/{len(d["repos"])}',15,t['red'],600,'text-anchor="end"'),rect(527,y+9,333,9,t['line'],3),rect(527,y+9,333*v/len(d['repos']),9,t['red'],3,'class="intro"')])
    return svg(t,538, f"GitHub activity: {d['total']} contributions in the past year and {len(d['repos'])} public projects.", "".join(b))


if __name__=="__main__":
    if "--snapshot" in sys.argv:
        counts={1106:1,1107:7,1108:2,1109:10,1110:1,1111:2,1114:4,1119:2,1120:6,1121:6,1122:1,1123:5,1211:18,1215:4,1216:8,1220:2,1224:5,1225:10,1226:2,1227:4}
        days=[]
        for i in range(365):
            dt=date(2025,12,28)+timedelta(days=i)
            n=counts.get(dt.month*100+dt.day,0)
            days.append(dict(date=dt.isoformat(),count=n,level=sum(n>=k for k in (1,3,6,10))))
        assert sum(v['count'] for v in days)==100
        data=dict(total=100,repos=[dict(language='Python')]*3,days=days)
    else:
        total,days=contributions()
        data=dict(total=total,days=days,repos=all_repos(),profile=api("/users/"+USER))
    for theme,t in THEMES.items():
        for name,fn in [('hero',hero),('activity',activity)]:
            (ASSETS/f"{name}-{theme}.svg").write_text(fn(data,t),encoding="utf-8")
