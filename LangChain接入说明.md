# LangChain工具调用Agent接入

2026-12-12：DeepSeek deepseek-chat真实调用通过，inspect_scene、evaluate_candidate、model_decision均执行，agent_runtime记录mode=langchain、fallback=false。7个Python测试通过。单图联调不代表完整测试集效果。

任务详情返回progressEvents数组，前端轮询并展示来自Python实际执行节点的事件。模型调用等待阶段只有等待状态；模型返回后记录实际工具名和简短执行说明。回调令牌用于任务级校验，不出现在URL。已使用多人脸素材任务做端到端验证，观察到检测、质量分析、工具调用、候选评价及最终策略事件。

服务启动自动读取python-service/.env，系统环境变量优先。该文件已被Git忽略，切勿提交密钥。离线实验默认不读取它，避免批量测试意外产生模型费用。可用scripts/verify_agent.py对一张本地图片执行受限在线验证。

## 运行配置

在python-service虚拟环境安装可选依赖，然后设置环境变量并启动Python服务。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-agent.txt
$env:AGENT_MODE = 'langchain'
$env:AGENT_MODEL = '填写支持工具调用的模型名称'
$env:AGENT_API_KEY = '在本机填写密钥，不提交到仓库'
# 可选：兼容接口服务地址
# $env:AGENT_BASE_URL = '服务商的兼容接口地址'
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

前端选择Agent自动策略即可。未设置AGENT_MODE时继续使用规则；模型故障或决策不合法时执行规则兜底。实际模式和兜底标记写入agent_runtime轨迹，不将规则冒充模型决策。

## 执行流程

本地检测和质量统计后，LangChain create_agent组织语言模型工具调用循环。inspect_scene返回人数、尺寸和质量统计；evaluate_candidate从原始图像重新生成候选图，返回ROI指标；模型根据工具反馈输出最终策略和简短理由。程序校验最终策略确实经过评价，且严格等级只能选择遮挡。

图片、base64、文件名和身份特征不进入模型消息。模型可接收场景统计；密钥从环境变量读取。工具轨迹是执行记录和简短决策理由，不是完整内部思维链。

最多8层图执行递归，每次模型请求超时5秒，禁用客户端重试。18秒预算在工具/决策检查点检查，属于协作式预算而非可抢占的硬超时，实际总时间可能超过18秒；Java当前30秒请求超时也需在真实模型联调时观察。

## 验证与论文

运行python -m unittest discover -s tests。可选依赖未安装时模型集成测试跳过；安装后用脚本模型驱动真实LangChain工具循环。该测试仅检查框架和约束，不代表已验证外部模型的选择质量。正式论文应补充指定模型的在线调用、延迟、选择一致性、约束违反率、兜底率，并与规则基线比较。

方法参考ReAct原文：https://arxiv.org/abs/2210.03629 。本实现使用工具调用形式组织观察与行动，不复现原论文所有任务或效果。
