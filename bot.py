"""
NO DRAMA TAYA — Telegram Channel Analytics Bot v2
"""
import os, json, sqlite3, logging
from datetime import datetime, timedelta
from collections import defaultdict
from telegram import Update, Bot
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
DB_PATH = "channel_stats.db"
TZ = 3

logging.basicConfig(format="%(asctime)s [%(levelname)s] %(message)s", level=logging.INFO)
logger = logging.getLogger(__name__)

DAYS = {0:"Понедельник",1:"Вторник",2:"Среда",3:"Четверг",4:"Пятница",5:"Суббота",6:"Воскресенье"}

def init_db():
    c = sqlite3.connect(DB_PATH)
    c.execute("""CREATE TABLE IF NOT EXISTS posts (
        message_id INTEGER PRIMARY KEY, channel_id INTEGER, date TEXT,
        weekday INTEGER, hour INTEGER, views INTEGER DEFAULT 0,
        reactions INTEGER DEFAULT 0, forwards INTEGER DEFAULT 0,
        text_preview TEXT, last_updated TEXT)""")
    c.commit(); c.close()

def upsert(mid, cid, d, wd, hr, v=0, r=0, f=0, txt=""):
    c = sqlite3.connect(DB_PATH)
    c.execute("""INSERT INTO posts VALUES (?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(message_id) DO UPDATE SET views=excluded.views,
        reactions=excluded.reactions, forwards=excluded.forwards,
        last_updated=excluded.last_updated""",
        (mid,cid,d,wd,hr,v,r,f,txt,datetime.utcnow().isoformat()))
    c.commit(); c.close()

def get_posts():
    c = sqlite3.connect(DB_PATH); c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM posts ORDER BY date DESC").fetchall()
    c.close(); return rows

def bar(val, mx, n=12):
    if mx==0: return "░"*n
    f=int(round(val/mx*n)); return "▓"*f+"░"*(n-f)

def count_react(m):
    if not hasattr(m,"reactions") or not m.reactions: return 0
    t=0
    if hasattr(m.reactions,"reactions"):
        for r in m.reactions.reactions: t+=r.total_count
    return t

def report(posts):
    if not posts: return "📊 Нет данных. Отправь мне файл result.json или подожди новых постов."
    bwd=defaultdict(lambda:{"v":[],"r":[],"c":0})
    bhr=defaultdict(lambda:{"v":[],"r":[],"c":0})
    bdh=defaultdict(lambda:{"v":[],"r":[],"c":0})
    for p in posts:
        wd,hr,v,r=p["weekday"],p["hour"],p["views"] or 0,p["reactions"] or 0
        for d,k in [(bwd,wd),(bhr,hr),(bdh,(wd,hr))]:
            d[k]["v"].append(v); d[k]["r"].append(r); d[k]["c"]+=1
    tv=sum(p["views"] or 0 for p in posts)
    tr=sum(p["reactions"] or 0 for p in posts)
    L=[]
    L.append("📊 АНАЛИТИКА ПРАЙМ-ТАЙМА")
    L.append("Постов: {} | Просмотров: {:,} | Реакций: {:,}".format(len(posts),tv,tr))
    L.append("")
    L.append("📅 ПО ДНЯМ НЕДЕЛИ")
    L.append("")
    da={}
    for wd in range(7):
        d=bwd.get(wd)
        if d and d["c"]>0: da[wd]=(sum(d["v"])/d["c"], sum(d["r"])/d["c"], d["c"])
    if da:
        mx=max(x[0] for x in da.values())
        for wd in range(7):
            if wd in da:
                av,ar,cnt=da[wd]; s=" *" if av==mx else ""
                L.append("  {} {} {:>6.0f} views {:>4.1f} react ({}){} ".format(DAYS[wd],bar(av,mx),av,ar,cnt,s))
            else:
                L.append("  {} — нет постов".format(DAYS[wd]))
    L.append("")
    L.append("🕐 ПО ЧАСАМ (MSK)")
    L.append("")
    ha={}
    for hr in range(24):
        d=bhr.get(hr)
        if d and d["c"]>0: ha[hr]=(sum(d["v"])/d["c"], sum(d["r"])/d["c"], d["c"])
    if ha:
        mx=max(x[0] for x in ha.values())
        for hr in range(24):
            if hr in ha:
                av,ar,cnt=ha[hr]; s=" *" if av==mx else ""
                L.append("  {:02d}:00 {} {:>6.0f} views {:>4.1f} react ({}){}".format(hr,bar(av,mx),av,ar,cnt,s))
    L.append("")
    L.append("🏆 ТОП-5 СЛОТОВ (день+час)")
    L.append("")
    combo=[]
    for (wd,hr),d in bdh.items():
        if d["c"]>0: combo.append((wd,hr,sum(d["v"])/d["c"],sum(d["r"])/d["c"],d["c"]))
    combo.sort(key=lambda x:x[2],reverse=True)
    medals=["1.","2.","3.","4.","5."]
    for i,(wd,hr,av,ar,cnt) in enumerate(combo[:5]):
        L.append("  {} {} {:02d}:00 — {:.0f} views {:.1f} react ({})".format(medals[i],DAYS[wd],hr,av,ar,cnt))
    L.append("")
    L.append("🔥 ТОП-5 ПОСТОВ")
    L.append("")
    sp=sorted(posts,key=lambda p:p["views"] or 0,reverse=True)
    for i,p in enumerate(sp[:5]):
        pr=(p["text_preview"] or "")[:50]
        if len(p["text_preview"] or "")>50: pr+="..."
        L.append("  {}. {:,} views {} react | {} {:02d}:00 | {}".format(i+1,p["views"] or 0,p["reactions"] or 0,DAYS[p["weekday"]],p["hour"],pr))
    L.append("")
    L.append("Публикуй в слоты с * — там макс охват")
    return "\n".join(L)

async def on_post(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    m=update.channel_post or update.edited_channel_post
    if not m: return
    dt=m.date+timedelta(hours=TZ); txt=""
    if m.text: txt=m.text[:200]
    elif m.caption: txt=m.caption[:200]
    upsert(m.message_id,m.chat.id,dt.isoformat(),dt.weekday(),dt.hour,0,count_react(m),0,txt)
    logger.info("Saved post #{}".format(m.message_id))

async def do_import(message, ctx):
    await message.reply_text("⏳ Обрабатываю файл...")
    try:
        f=await ctx.bot.get_file(message.document.file_id)
        raw=await f.download_as_bytearray()
        data=json.loads(raw.decode("utf-8"))
        msgs=data.get("messages",[]); cid=data.get("id",0); n=0
        for m in msgs:
            if m.get("type")!="message": continue
            ds=m.get("date","")
            if not ds: continue
            dt=datetime.fromisoformat(ds); txt=m.get("text","")
            if isinstance(txt,list): txt=" ".join(t if isinstance(t,str) else t.get("text","") for t in txt)
            v=m.get("views",0) or 0; rx=0
            for r in m.get("reactions",[]): rx+=r.get("count",0)
            upsert(m.get("id",0),cid,dt.isoformat(),dt.weekday(),dt.hour,v,rx,0,txt[:200]); n+=1
        await message.reply_text("✅ Импортировано {} постов!\nТеперь жми /stats".format(n))
    except Exception as e:
        await message.reply_text("❌ Ошибка: {}".format(str(e)))

async def handle_document(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.message and update.message.document:
        name = update.message.document.file_name or ""
        if name.endswith(".json"):
            await do_import(update.message, ctx)
        else:
            await update.message.reply_text("Отправь мне файл result.json из экспорта Telegram Desktop")

async def cmd_import(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if update.message and update.message.document:
        await do_import(update.message, ctx)
    else:
        await update.message.reply_text("Отправь мне файл result.json — просто перетащи его в чат")

async def cmd_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(report(get_posts()))

async def cmd_top(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    posts=get_posts()
    if not posts: await update.message.reply_text("Нет данных."); return
    sp=sorted(posts,key=lambda p:p["reactions"] or 0,reverse=True)
    L=["🔥 ТОП-10 ПО РЕАКЦИЯМ\n"]
    for i,p in enumerate(sp[:10]):
        pr=(p["text_preview"] or "")[:60]
        L.append("{}. {} react {:,} views | {} {:02d}:00\n   {}\n".format(i+1,p["reactions"] or 0,p["views"] or 0,DAYS[p["weekday"]],p["hour"],pr))
    await update.message.reply_text("\n".join(L))

async def cmd_export(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    if os.path.exists(DB_PATH):
        await update.message.reply_document(document=open(DB_PATH,"rb"),filename="channel_stats.db")
    else: await update.message.reply_text("База пуста.")

async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("📊 NO DRAMA Analytics Bot\n\n/stats — аналитика прайм-тайма\n/top — топ по реакциям\n/export — скачать базу\n/help — справка\n\nДля импорта просто отправь файл result.json в чат!")

def main():
    if not BOT_TOKEN: print("BOT_TOKEN=xxx python3 bot.py"); return
    init_db()
    app=Application.builder().token(BOT_TOKEN).build()
    app.add_handler(MessageHandler(filters.UpdateType.CHANNEL_POST|filters.UpdateType.EDITED_CHANNEL_POST, on_post))
    app.add_handler(MessageHandler(filters.Document.ALL & ~filters.COMMAND, handle_document))
    for cmd,fn in [("stats",cmd_stats),("top",cmd_top),("import",cmd_import),("export",cmd_export),("help",cmd_help),("start",cmd_help)]:
        app.add_handler(CommandHandler(cmd,fn))
    logger.info("🚀 Bot v2 started!")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__=="__main__": main()
