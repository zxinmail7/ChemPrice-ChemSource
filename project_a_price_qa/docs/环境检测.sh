#!/bin/bash
# ChemProcure 部署环境检测脚本
# 用法：在 AutoDL 终端里直接执行  bash <本脚本>  或逐段复制粘贴

echo "=============================================="
echo " ChemProcure 部署环境检测"
echo "=============================================="

echo ""
echo "[1] Python 版本"
python --version

echo ""
echo "[2] GPU 与显存"
nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader 2>/dev/null || echo "✗ GPU 不可用"

echo ""
echo "[3] PyTorch + CUDA 可用性（最关键）"
python -c "
import torch
print('torch 版本:', torch.__version__)
print('CUDA 可用:', torch.cuda.is_available())
print('CUDA 版本:', torch.version.cuda)
print('GPU 数量:', torch.cuda.device_count())
if torch.cuda.is_available():
    print('GPU 名称:', torch.cuda.get_device_name(0))
    print('显存总量(GB):', round(torch.cuda.get_device_properties(0).total_memory/1024**3, 1))
" 2>&1

echo ""
echo "[4] vLLM"
python -c "import vllm; print('vllm 版本:', vllm.__version__)" 2>&1
if [ $? -eq 0 ]; then echo "→ vLLM 已安装且可导入"; else echo "→ vLLM 未安装或不可用（注意看上面的报错信息）"; fi

echo ""
echo "[5] 模型下载工具"
python -c "import modelscope; print('modelscope:', modelscope.__version__)" 2>/dev/null && echo "→ modelscope 已装" || echo "→ modelscope 未装"
python -c "import transformers; print('transformers:', transformers.__version__)" 2>/dev/null && echo "→ transformers 已装" || echo "→ transformers 未装"

echo ""
echo "[6] 数据盘空间"
df -h /root/autodl-tmp 2>/dev/null | tail -1

echo ""
echo "[7] 数据盘已有模型目录"
ls -d /root/autodl-tmp/*/ 2>/dev/null || echo "（暂无模型目录）"

echo ""
echo "=============================================="
echo " 检测完成。请把上面完整输出截图发我，我判断缺什么、下一步怎么补。"
echo "=============================================="
