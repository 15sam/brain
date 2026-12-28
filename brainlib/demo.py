"""`brain demo`: a made-up year of work. It reads none of your sessions and opens nothing."""
import random
import time
from collections import Counter, defaultdict

from . import common as C
from . import index, launch, search, ui

# project: (months ago it began, months it lasted, shared topics, session titles)
WORLD = {
    "portfolio": (12, 9, "react css deploy design responsive images", ["Landing page redesign", "Fix images on phones", "Deploy to a custom domain"]),
    "web-shop": (11, 11, "login password session payment checkout stripe database react", ["Login and signup", "Checkout with Stripe", "Slow product search", "Password reset emails", "Cart loses items"]),
    "thesis": (11, 5, "latex references charts python statistics", ["Clean up the references", "Charts for chapter three", "Survey statistics"]),
    "recipe-bot": (10, 4, "chatbot prompt embedding search python api", ["Recipe search by ingredients", "Bot answers off topic", "Meal plan prompt"]),
    "home-lab": (10, 10, "docker server backup network monitoring linux", ["Nightly backups to the NAS", "Docker network is broken", "Alerts when a disk fills up"]),
    "budget-tracker": (9, 6, "database charts csv import react login", ["Import bank CSV files", "Monthly spending charts", "Login with a passkey"]),
    "weather-dash": (9, 3, "charts api cache python", ["Hourly forecast chart", "Cache the weather API"]),
    "mobile-app": (8, 8, "login session push notification react offline sync payment", ["Offline sync conflicts", "Push notifications on Android", "Login keeps expiring", "Payment sheet crashes"]),
    "invoice-parser": (8, 5, "pdf parser python tests csv import", ["Read totals from scanned PDFs", "Tests for odd invoices", "Export to CSV"]),
    "docs-site": (7, 6, "search design markdown deploy css", ["Search across the docs", "Dark mode", "Broken links checker"]),
    "game-engine": (7, 4, "physics shader performance rust", ["Collision bugs", "Water shader", "Frame drops with many sprites"]),
    "chat-server": (6, 6, "websocket login session server performance database cache", ["Messages arrive twice", "Scale to more rooms", "Session tokens leak in logs"]),
    "photo-sorter": (6, 3, "images embedding python performance search", ["Group similar photos", "Find blurry shots", "Speed up thumbnails"]),
    "trip-planner": (5, 3, "api maps react offline prompt", ["Route between cities", "Offline maps", "Packing list prompt"]),
    "chess-ai": (5, 4, "python performance training rust", ["Opening book", "Search is too slow", "Train on master games"]),
    "infra": (5, 5, "docker deploy server monitoring network database backup", ["Zero downtime deploys", "Database backup restore test", "Cut the cloud bill"]),
    "ml-notebooks": (4, 4, "python training statistics charts embedding", ["Fine tune a small model", "Compare embeddings", "Leaking test data"]),
    "browser-ext": (4, 2, "react css sync offline", ["Save tabs for later", "Sync between browsers"]),
    "music-player": (3, 3, "offline cache performance shader", ["Gapless playback", "Visualizer with shaders"]),
    "support-inbox": (3, 3, "chatbot prompt embedding search database csv", ["Draft replies from old tickets", "Find duplicate tickets", "Tone of voice prompt"]),
    "fitness-app": (2, 2, "charts sync push notification login session", ["Import watch data", "Weekly progress charts", "Users get logged out"]),
    "cli-tools": (2, 2, "rust tests parser linux", ["Faster file search", "Config file parser"]),
    "rate-limiter": (1.5, 1.5, "server cache performance tests api", ["Sliding window limits", "Load test the API"]),
    "booking-site": (1, 1, "payment checkout calendar react database login", ["Calendar with time zones", "Double bookings"]),
}
ASKS = {
    "Password reset emails": ("the reset link should expire after 30 minutes", "Reset links now expire after 30 minutes and work once. All 14 tests pass. Next: the email template.", "auth/reset.py emails/reset.html tests/test_reset.py"),
    "Login keeps expiring": ("users are logged out every hour, why?", "The refresh token was never renewed. I fixed that and added a test for it.", "auth/session.ts auth/session.test.ts"),
    "Checkout with Stripe": ("handle cards that need 3D Secure", "Checkout now handles 3D Secure, and failed payments return to the cart.", "checkout/stripe.py checkout/cart.py"),
    "Zero downtime deploys": ("can we roll back automatically if health checks fail?", "I have a rollback plan ready. Should I apply it to production?", "deploy/rollout.yml deploy/health.sh"),
}


def sessions(now=None):
    now, rng, out = now or time.time(), random.Random(11), []
    for p, (began, lasted, topics, titles) in WORLD.items():
        for i in range(max(len(titles), int(lasted * 1.1))):
            more = [t for t in titles if t not in ASKS] or titles     # the featured ones appear once
            title = titles[i] if i < len(titles) else f"{more[i % len(more)]}, part {i // len(titles) + 1}"
            made = now - 86400 * 30.4 * max(0.05, began - lasted * i / max(len(titles), int(lasted * 1.1)))
            done = min(now - 3600 * rng.uniform(2, 60), made + 86400 * rng.uniform(1, 25))
            ask, last, files = ASKS.get(title, (f"next step for {title.lower()}", f"{title}: done, and the tests pass.", "src/main.py"))
            n = int(rng.lognormvariate(3.1, 0.8)) + 3
            s = {"key": f"demo:{p}-{i}", "tool": rng.choice(["claude", "claude", "agy", "codex"]), "id": f"{p}-{i}",
                 "kind": "live", "title": title, "cwd": str(C.HOME / p), "project": p, "created": made, "updated": done,
                 "prompts": n, "hidden": "", "first": title, "ask": ask, "last": last, "files": "\n".join(files.split()), "ref": "",
                 "account": "", "body": f"{title}\n{topics}\n{ask}"}
            out.append(s)
    for title, ago in (("Zero downtime deploys", 240), ("Double bookings", 60), ("Import watch data", 900)):
        s = max((s for s in out if s["title"] == title), key=lambda s: s["updated"])
        s["updated"] = now - ago                       # these three are open right now
    for s in out:
        s["terms"] = index.term_weights(s)
    return out


def live(found, now=None):
    now = now or time.time()

    out = {}
    for title, state, why in (("Zero downtime deploys", "waiting", "approve the rollback plan"),
                              ("Double bookings", "busy", ""), ("Import watch data", "idle", "")):
        s = next(s for s in found if s["title"] == title)
        out[s["key"]] = {"pid": 0, "state": state, "why": why, "since": s["updated"]}
    return out


class Demo(ui.App):
    """The real window, fed with the made-up year. Nothing is saved and nothing is opened."""
    demo = True
    exists = staticmethod(lambda path: True)

    def load(self):
        self.sessions = sessions()
        seen = defaultdict(Counter)
        for s in self.sessions:
            C.tokens(s["body"], seen=seen)
        words = {t: how.most_common(1)[0][0] for t, how in seen.items()}
        self.links, self.problems = index.related(self.sessions, words, least=2, floor=0.12), []
        self.engine, self.nick_of = search.Engine(self.sessions), {}
        if self.brain:
            self.brain.know(self.projects(), self.links)
        self.think()

    def saved_skip(self):
        return False

    def saved_copy(self):
        return False

    def save(self, key, value):
        return True                     # nothing is saved in the demo

    def look_live(self):
        return live(self.sessions)

    def check(self, s):
        return launch.Check()

    def installed(self, tool):
        return True

    def plan_for(self, s, action, message):
        how = {"resume": "open", "fork": "continue in a copy of"}.get(action, f"hand over to {action[3:]}:")
        return self.pretend(f"{how} {launch.NAMES[s['tool']]} · {s['title']}", message)

    def plan_new(self, tool, topic, cwd, learn_from):
        learned = f" that learns from {learn_from['project']}" if learn_from else ""
        return self.pretend(f"start a new {launch.NAMES[tool or launch.default_tool()]} chat in {launch.tilde(cwd)}{learned}", topic)

    @staticmethod
    def pretend(what, message):
        return launch.Plan([], "", what + (f", and say “{C.one_line(message, 80)}”" if message else ""))

    def save_nick(self):
        self.end_nick()
        self.tell("This is the demo, so nothing is saved.")


def main(lapse=False):
    app = Demo(window=True, lapse=lapse)
    plan = app.run()
    if plan:
        print(f"Demo: Brain would now {plan.label}")
    return 0
