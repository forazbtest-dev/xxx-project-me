"""تشغيل الموقع.
للتطوير:   python run.py
للإنتاج:   waitress-serve --listen=0.0.0.0:8000 --call run:create   (خلف HTTPS + ATLOB_SECURE_COOKIES=1)
"""
import os

from atlob import create_app


def create():
    return create_app()


app = create_app()

if __name__ == "__main__":
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "5000")), debug=False)
