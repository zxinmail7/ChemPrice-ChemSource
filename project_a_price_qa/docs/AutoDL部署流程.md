# AutoDL 部署大模型 · 四步流程

> 目标：在 AutoDL 租一张 GPU，部署 Qwen2.5-7B（或 ChatGLM3-6B），暴露 OpenAI 兼容 API，让本地后端接上。
> 全程约 30-40 分钟（含下载模型）。

---

## 第 1 步：租卡 + 选镜像（约 5 分钟）

1. 打开 AutoDL 官网 <https://www.autodl.com>，注册登录。
2. 点「算力市场」，选一台 GPU 实例：
   - **推荐 RTX 4090（24G 显存）**，约 1.5 元/小时，7B 模型轻松跑；
   - 3090（24G）更便宜也能用。
3. 选镜像：**PyTorch 2.x 基础镜像**（含 CUDA 12.x + Python 3.10），不用选太复杂的。
4. 数据盘扩容按默认即可（模型约 15G，默认 30G 够）。
5. 创建实例，等状态变「运行中」。

---

## 第 2 步：登录 + 装 vLLM + 下载模型（约 15 分钟，主要耗时在下载）

在 AutoDL 控制台点实例的「**JupyterLab**」或「**SSH 登录**」，进入终端，执行：

```bash
# 1) 安装 vLLM（镜像已带 PyTorch，只需补装 vllm）
pip install vllm

# 2) 下载模型到数据盘（注意放 /root/autodl-tmp，别放系统盘）
pip install modelscope
cd /root/autodl-tmp
modelscope download --model Qwen/Qwen2.5-7B-Instruct --local_dir /root/autodl-tmp/Qwen2.5-7B-Instruct
```

> 国内用 ModelScope（魔搭）下载快。下载完 `/root/autodl-tmp/Qwen2.5-7B-Instruct` 里应该有模型权重文件。
> 想用 ChatGLM3-6B 也行，命令换成 `modelscope download --model ZhipuAI/chatglm3-6b --local_dir /root/autodl-tmp/chatglm3-6b`，后续步骤模型路径替换即可。

---

## 第 3 步：启动 OpenAI 兼容 API + 拿公网地址（约 3 分钟）

### 3.1 启动服务

```bash
python -m vllm.entrypoints.openai.api_server \
  --model /root/autodl-tmp/Qwen2.5-7B-Instruct \
  --served-model-name qwen2.5-7b \
  --host 0.0.0.0 \
  --port 8000
```

看到类似 `Application startup complete` 就说明服务起来了。

### 3.2 拿公网地址（关键）

AutoDL 容器默认不对外，需要用「**自定义服务**」映射端口：

1. 回到 AutoDL 控制台，找到你的实例，点「**自定义服务**」。
2. 添加服务：容器端口填 `8000`，确定。
3. 会生成一个公网地址，形如 `https://region-xxxx.autodl.com:4xxxx`，**复制这个地址**（注意是 https）。

> 记下这个地址，第 4 步要用。

---

## 第 4 步：本地后端连接 + 测试（约 3 分钟）

### 4.1 设置环境变量（Windows 用 PowerShell 或命令行）

在本地项目 `backend/` 目录下，设置 4 个环境变量：

```powershell
# Windows PowerShell
$env:LLM_MODE = "api"
$env:LLM_BASE_URL = "https://region-xxxx.autodl.com:4xxxx"   # 换成你第3步拿到的地址
$env:LLM_API_KEY = "none"
$env:LLM_MODEL = "qwen2.5-7b"
```

### 4.2 重启后端

```powershell
cd C:\Users\A\Desktop\招投标Agent项目\Workbuddy_源文件\化工原料采购招投标Agent\backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

### 4.3 测试

前端问一个问题，回答会从「检索原文兜底」变成**大模型生成式回答**。也可以在命令行快速验证：

```bash
python -c "from llm import llm; print(llm.chat('你好，介绍一下你自己'))"
```

有输出 = 大模型接通成功。

---

## 常见问题

| 问题 | 解决 |
|---|---|
| **公网地址连不上** | 检查自定义服务端口是否填的 8000；实例要保持运行 |
| **vllm 启动报显存不足** | 加 `--max-model-len 4096` 或换 3090/4090（24G） |
| **pip 下载慢** | 用 `pip install vllm -i https://pypi.tuna.tsinghua.edu.cn/simple` |
| **ModelScope 下载慢** | 换 huggingface 镜像：`export HF_ENDPOINT=https://hf-mirror.com` |
| **不部署也能演示** | 是的，不设 LLM_MODE=api，系统自动走检索原文兜底，演示不受影响 |

---

## 成本与关停提醒

- 4090 约 1.5 元/小时，**演示完记得关机/释放实例**，否则持续计费。
- 只做周二一次演示的话，租卡 + 部署 + 演示 + 关机，总成本大概 **几块钱**。
