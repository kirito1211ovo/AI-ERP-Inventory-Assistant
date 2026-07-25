import json
import re
import requests
import uvicorn
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from typing import Tuple, Dict, List

app = FastAPI(title="Ollama-Odoo 中转代理｜方案A 直连PG库存查询")
OLLAMA_API_URL = "http://127.0.0.1:11434/v1/chat/completions"

# ===================== 1、PostgreSQL Odoo数据库配置 =====================
PG_CONFIG = { 
    "dbname": "my_erp",
    "user": "odoo",
    "password": "odoo",
    "host": "127.0.0.1",
    "port": 5432
}

# 全局异常统一返回格式
@app.exception_handler(RequestValidationError)
async def validate_err(req: Request, exc: RequestValidationError):
    print(f"【参数校验失败】{exc.errors()}")
    return JSONResponse(status_code=422, content={"code":422, "msg":"请求参数非法，请检查入参"})

@app.exception_handler(Exception)
async def global_err(req: Request, exc: Exception):
    print(f"【服务全局异常】{str(exc)}")
    return JSONResponse(status_code=500, content={"code":500, "msg":"服务内部异常，请稍后重试"})

# ===================== 2、原子化库存SQL查询函数（带日志+异常捕获） =====================
def get_top_stock(top_num: int, sort_desc: bool = True) -> List[dict]:
    if not isinstance(top_num, int) or top_num <= 0:
        raise HTTPException(status_code=400, detail="top_num必须为大于0的整数")
    sort_sql = "DESC" if sort_desc else "ASC"
    sql = f"""
        SELECT
            pp.default_code,
            pt.name,
            COALESCE(SUM(sq.quantity), 0) AS on_hand
        FROM stock_quant sq
        JOIN product_product pp ON sq.product_id = pp.id
        JOIN product_template pt ON pp.product_tmpl_id = pt.id
        JOIN stock_location sl ON sq.location_id = sl.id
        WHERE
            sl.usage = 'internal'
            AND pp.active = true
            AND pp.default_code IS NOT NULL
        GROUP BY pp.id, pt.name, pp.default_code
        ORDER BY on_hand {sort_sql}
        LIMIT %s;
    """
    try:
        print(f"\n【库存SQL执行】查询条数：{top_num}，排序规则：{sort_sql}")
        conn = psycopg2.connect(**PG_CONFIG)
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(sql, (top_num,))
        rows = cur.fetchall()
        print(f"【SQL查询原始结果】{rows}")
        cur.close()
        conn.close()
        return [dict(row) for row in rows]
    except psycopg2.OperationalError:
        print("【数据库连接失败】PostgreSQL服务离线/账号密码错误")
        raise HTTPException(status_code=503, detail="数据库连接失败，ERP库存服务暂时不可用")
    except Exception as e:
        print("【数据库查询异常】", str(e))
        raise HTTPException(status_code=500, detail="库存数据查询失败")

# ===================== 3、高层工具定义 =====================
INVENTORY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "inventory_query_highest_stock",
            "description": "查询实物在手库存最多的N款产品，返回产品编码、名称、在手库存，输出Markdown表格",
            "parameters": {
                "type": "object",
                "required": ["top_num"],
                "properties": {"top_num": {"type": "integer", "description": "查询条数，如5"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inventory_query_lowest_stock",
            "description": "查询实物在手库存最少的N款产品，返回产品编码、名称、在手库存，输出Markdown表格",
            "parameters": {
                "type": "object",
                "required": ["top_num"],
                "properties": {"top_num": {"type": "integer", "description": "查询条数，如5"}}
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "inventory_query_by_category",
            "description": "按产品分类查询库存，本次暂不实现，仅占位",
            "parameters": {
                "type": "object",
                "required": ["category_name"],
                "properties": {
                    "category_name": {"type": "string"},
                    "top_num": {"type": "integer", "default": 20}
                }
            }
        }
    }
]

# ===================== 4、工具调用拦截核心 =====================
def intercept_inventory_tool(tool_calls: List[dict]) -> Tuple[bool, str | None]:
    for call in tool_calls:
        fn = call["function"]
        tool_name = fn["name"]
        print(f"\n【拦截命中高层库存工具】工具名称：{tool_name}")
        args = json.loads(fn["arguments"])
        top_num = args.get("top_num", 5)
        if not isinstance(top_num, int) or top_num <= 0:
            raise HTTPException(status_code=400, detail="top_num必须为大于0的整数")
        print(f"【工具入参】top_num = {top_num}")
        if tool_name == "inventory_query_highest_stock":
            data = get_top_stock(top_num, sort_desc=True)
        elif tool_name == "inventory_query_lowest_stock":
            data = get_top_stock(top_num, sort_desc=False)
        else:
            continue
        md_table = "| 产品编码 | 产品名称 | 在手库存 |\n| ---- | ---- | ---- |\n"
        for item in data:
            md_table += f"| {item['default_code']} | {item['name']} | {item['on_hand']} |\n"
        print(f"【最终生成返回表格】\n{md_table}")
        return True, md_table
    return False, None

# ===================== 5、主接口 =====================
@app.post("/v1/chat/completions")
async def chat_completions(request: Request):
    raw_req = await request.json()
    print(f"\n【收到客户端完整请求】{json.dumps(raw_req,ensure_ascii=False)[:500]}...")
    messages = raw_req.get("messages", [])
    pure_system = """
## 强制规则
1. 用户询问库存，仅使用内置高层工具：inventory_query_highest_stock / inventory_query_lowest_stock
2. 禁止自行编写MCP底层工具调用，禁止输出XML <tool_use>
3. 拿到工具返回数据后，仅输出标准Markdown表格，不额外解释
4. 严禁编造不存在的产品、库存数据，严格使用工具返回结果
# 新增这条规则
5. 若用户要求查询数量为负数、0、非数字，禁止调用工具，直接文字回复用户：查询数量必须是大于0的正整数
## 可用高层工具列表
1. inventory_query_highest_stock：查询在手库存最多N个产品，参数top_num
2. inventory_query_lowest_stock：查询在手库存最少N个产品，参数top_num
3. inventory_query_by_category：按分类查询库存
"""
    for msg in messages:
        if msg["role"] == "system":
            msg["content"] = pure_system
            break
    raw_req["tools"] = INVENTORY_TOOLS
    raw_req["tool_choice"] = "auto"
    # 转发Ollama
    try:
        ollama_resp = requests.post(OLLAMA_API_URL, json=raw_req, timeout=180)
    except Exception as e:
        print(f"【Ollama大模型服务连接失败】{str(e)}")
        raise HTTPException(status_code=503, detail="本地大模型服务未启动，请检查Ollama")
    ollama_data = ollama_resp.json()
    choices = ollama_data.get("choices", [])
    if not choices:
        return JSONResponse(content=ollama_data)
    first_choice = choices[0]
    msg = first_choice["message"]
    if "tool_calls" in msg and len(msg["tool_calls"]) > 0:
        intercept_ok, table_text = intercept_inventory_tool(msg["tool_calls"])
        if intercept_ok:
            final_resp = {
                "id": ollama_data["id"],
                "object": "chat.completion",
                "created": ollama_data["created"],
                "model": ollama_data["model"],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": table_text},
                        "finish_reason": "stop"
                    }
                ],
                "usage": ollama_data["usage"]
            }
            print(f"【直接返回库存表格给客户端】")
            return JSONResponse(content=final_resp)
    return JSONResponse(content=ollama_data)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8180, log_level="info")
