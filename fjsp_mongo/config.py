from pymongo import MongoClient

MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "fjsp_db"

client = MongoClient(MONGO_URI)
db = client[DB_NAME]

machines_col = db["machines"]
plans_col = db["plans"]
jobs_col = db["jobs"]
tasks_col = db["tasks"]
meta_col = db["meta"]
