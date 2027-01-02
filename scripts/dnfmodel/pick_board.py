"""Local review snapshot with no order information."""
from datetime import datetime
from html import escape
import os
import uuid

LABEL = dict(held="待排查", pending="待复核", recut="待重取", rerecord="待返录", transferred="已移交",
             reviewed="已复核", open="未领", busy="复核中", ok="已看", timing="择时", gear="装备", identity="造型")
HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>DNF · 动作复核</title>
<style>
body{max-width:1160px;margin:auto;padding:24px;color:#eef2f3;background:#14181d;font:15px/1.65 system-ui,"Microsoft YaHei"}
p,small{color:#adb9c3}a{color:#ffc670}h1{margin:0}b{color:#82ddc4}header{position:sticky;top:0;padding:12px 0;background:#14181dfa}
input,select{font:inherit;background:#20262f;color:#eee;border:1px solid #404751;border-radius:6px;padding:7px}
article{margin:10px 0;padding:14px;background:#20262f;border-left:3px solid #d9984c;border-radius:6px}
article[data-state=reviewed]{border-color:#82ddc4}article[data-state=held]{border-color:#ff8176}
strong{font-size:17px}img{max-width:100%;image-rendering:pixelated}
summary{cursor:pointer}code{overflow-wrap:anywhere;color:#a6b6c8}aside{color:#ffe1a2}</style>"""
FOOT="""<script>
const q=document.querySelector('input'),s=document.querySelector('select');
function filter(){let n=0;for(const a of document.querySelectorAll('article')){
a.hidden=(s.value&&s.value!==a.dataset.state)||!a.textContent.toLowerCase().includes(q.value.trim().toLowerCase());
if(!a.hidden)n++}document.querySelector('output').textContent='　'+n+' 段'}
q.oninput=filter;s.onchange=filter;filter()
</script></html>"""


def render(folder, rows):
    options = "".join(f'<option value="{k}">{LABEL[k]}</option>' for k in
                      ("held","pending","recut","rerecord","transferred","reviewed"))
    passed = sum(1 for r in rows if r["state"]=="reviewed" and not r["error"])
    docs = [HEAD,'<small>DNF　/　本机复核　·　'+datetime.now().isoformat(timespec="seconds")+'</small>',
            f'<h1>分段挑帧与装备复核</h1><b>共 {len(rows)} 段　·　三项已复核 {passed} 段</b>',
            '<p>离线候选，未写入工程。左起为原控片、时窗中点、建议时点及备选。脚底、握心和造型须连播复看。</p>',
            '<header><input placeholder="搜角色、段号、复核人" aria-label="搜索"> <select aria-label="状态">'
            '<option value="">所有状态</option>'+options+'</select><output></output></header>']
    for r in rows:
        state = "held" if r["error"] else r["state"]
        desc = "　".join(LABEL[k]+" · "+LABEL[v[0]]+(" / "+escape(v[1]) if v[1] else "")
                        for k,v in r["reviews"].items())
        ident = r["id"]
        docs.append(f'<article data-state="{state}"><strong>{escape(r["project"])}　{escape(r["stage"])}</strong>'
                    f'　<b>{LABEL[state]}</b>　{desc}<br><code>{ident}</code>')
        if r["error"]:
            docs.append("<aside>"+escape(r["error"])+"</aside>")
        elif r.get("proposal"):
            paths = [(folder/ident/"proposal.json","建议与来源")]
            for role in ("gear","identity"):
                paths.extend((p, LABEL[role]+" · "+p.parent.name[-6:]) for p in
                             sorted((folder/ident).glob(role+"-*/"+role+".json")))
            docs.append("<nav>"+"　".join(f'<a href="{escape(p.as_uri())}">{name}</a>' for p,name in paths)+"</nav>")
            src=(folder/ident/"timing.png").as_uri()
            docs.append(f'<details><summary>展开原尺寸对照</summary><img loading="lazy" alt="择时对照" src="{escape(src)}"></details>')
        docs.append("</article>")
    path=folder/"index.html"
    tmp=folder/(uuid.uuid4().hex+".tmp")
    tmp.write_text("".join(docs)+FOOT,"utf-8")
    os.replace(tmp,path)
    return dict(page=str(path), total=len(rows), reviewed=passed)
