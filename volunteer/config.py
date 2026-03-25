import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SECRET_KEY = os.getenv("SECRET_KEY")
    RECAPTCHA_SECRET = os.getenv("RECAPTCHA_SECRET")

    MYSQL_HOST = "localhost"
    MYSQL_USER = "root"
    MYSQL_PASSWORD = "Openme@1233"
    MYSQL_DB = "fest_management"