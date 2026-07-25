import pymysql
import requests

conn = pymysql.connect(
    host='localhost', user='erp_user', password='123456', database='erp_db'
)
cursor = conn.cursor()
cursor.execute("SELECT name, stock FROM products WHERE stock < 10;")
low_stock_items = cursor.fetchall()
conn.close()

if low_stock_items:
    prompt = f"以下商品库存低于10件：{low_stock_items}。请生成一条简洁的库存告警通知，提醒采购部门补货。"
    response = requests.post("http://localhost:11434/api/generate",
        json={"model": "qwen:7b", "prompt": prompt, "stream": False})
    print("🚨 库存告警：", response.json()['response'])
else:
    print("✅ 所有库存充足，无告警。")
