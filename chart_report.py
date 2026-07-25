import requests
import pymysql
import re
import matplotlib.pyplot as plt
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['WenQuanYi Zen Hei', 'DejaVu Sans', 'sans-serif']
matplotlib.rcParams['axes.unicode_minus'] = False

# --- 第1步：让 AI 根据你的自然语言生成 SQL ---
user_question = input("🤔 请输入您想生成图表的查询（例如：按库存从高到低列出商品）: ")

ai_response = requests.post("http://localhost:11434/api/generate",
    json={
        "model": "qwen:7b",
        "prompt": f"你是一个ERP数据库专家。请根据以下要求，只输出一条SQL查询语句，不要包含任何解释或额外文本。表名是 products，字段有 id, name, price, stock。用户的问题是：{user_question}",
        "stream": False
    })

sql = ai_response.json()['response']
sql = re.sub(r'```sql|```', '', sql).strip()
print(f"\n🤖 AI 生成的 SQL: {sql}\n")

# --- 第2步：连接数据库并执行 SQL ---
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
    
    if not results:
        print("❌ 查询结果为空，无法生成图表。")
        conn.close()
        exit()
    
    print("✅ 查询成功，正在生成图表...")

    # --- 第3步：用 matplotlib 绘制柱状图 ---
    # 假设查询结果第一列是名称，第二列是数值（比如库存或价格）
    # 如果查询结果有两列以上，取前两列作为图表数据
    names = [row[1] if len(row) > 1 else str(row[0]) for row in results]
    values = [row[3] if len(row) > 2 else row[1] if len(row) > 1 else row[0] for row in results]
    
    # 如果数据太多，只取前20条，避免图表太挤
    if len(names) > 20:
        names = names[:20]
        values = values[:20]
        print("⚠️ 数据超过20条，仅显示前20条。")
    
    plt.figure(figsize=(12, 6))
    plt.barh(names, values)  # 横向柱状图，更易读
    plt.xlabel("数值")
    plt.title("📊 AI 查询结果图表")
    plt.tight_layout()
    
    # 保存到桌面
    output_path = "/home/kirito/桌面/图表报告.png"
    plt.savefig(output_path)
    print(f"✅ 图表已保存到：{output_path}")

except Exception as e:
    print(f"❌ 执行失败: {e}")
finally:
    conn.close()
