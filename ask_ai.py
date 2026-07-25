import requests

# 注意：这里使用的是 api/generate 接口，适合一问一答
response = requests.post("http://localhost:11434/api/generate", 
    json={
        "model": "qwen:7b", 
        "prompt":"请帮我统计 products 表中价格最高的 5 个商品。" , 
        "stream": False
    })

print(response.json()['response'])
