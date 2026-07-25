import requests
import pymysql
import re

# --- 第1步：让 AI 根据你的自然语言生成 SQL ---
user_question = input("🤔 请输入您想查询的问题（例如：查询库存大于20的商品）: ")

ai_response = requests.post("http://localhost:11434/api/generate",
    json={
        "model": "qwen:7b",
        "prompt": f"你是一个ERP数据库专家。请根据以下要求，只输出一条SQL查询语句，不要包含任何解释或额外文本。表名是 products，字段有 id, name, price, stock。用户的问题是：{user_question}",
        "stream": False
    })

sql = ai_response.json()['response']
# 清理可能出现的 Markdown 格式（移除 ```sql 和 ```）
sql = re.sub(r'```sql|```', '', sql).strip()
print(f"\n🤖 AI 生成的 SQL: {sql}\n")

# --- 第2步：连接数据库并执行这条 SQL ---
conn = pymysql.connect(
    host='localhost',
    user='erp_user',
    password='123456',
    database='erp_db'
)
cursor = conn.cursor()

try:
    cursor.execute(sql)
    results = cursor.fetchall()
    print("✅ 查询结果：")
       # --- 第3步：让 AI 解读查询结果（可选） ---
    if results:
       summary_prompt = f"我刚刚查询数据库得到了以下结果，这是一个包含商品信息的列表：{results}。请先数一数总共有多少条记录，然后用一句简洁的中文总结这些数据告诉用户。"
       summary_response = requests.post("http://localhost:11434/api/generate",
           json={"model": "qwen:7b", "prompt": summary_prompt, "stream": False})
       print("\n📊 AI 解读：", summary_response.json()['response'])
    for row in results:
        print(row)
except Exception as e:
    print(f"❌ 执行失败: {e}")
finally:
    conn.close()
    
