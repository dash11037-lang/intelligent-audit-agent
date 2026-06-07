# 智审链网站接入与部署指南

本项目已经是一个 Streamlit Web 应用，入口文件是 `app.py`，依赖文件是 `requirements.txt`。可以用三种方式接入网站。

## 方案一：本机网页访问

适合自己演示、课堂答辩、老师在同一台电脑上查看。

```powershell
cd "C:\Users\MIo\Documents\智能审计系统"
streamlit run app.py
```

访问：

```text
http://127.0.0.1:8501
```

也可以直接双击：

```text
start_app.bat
```

## 方案二：局域网共享

适合同一 Wi-Fi 或同一校园网内让别人访问你的电脑。

1. 启动程序：

```powershell
streamlit run app.py --server.address 0.0.0.0 --server.port 8501
```

2. 查询本机局域网 IP：

```powershell
ipconfig
```

找到类似 `192.168.x.x` 的 IPv4 地址。

3. 让同一网络下的其他人访问：

```text
http://你的IPv4地址:8501
```

例如：

```text
http://192.168.1.25:8501
```

如果无法访问，需要允许 Windows 防火墙放行 Python 或 8501 端口。

## 方案三：公网网站部署

适合生成一个真正可分享的网址，老师或同学不用连接你的电脑也能打开。

推荐使用 Streamlit Community Cloud，因为本项目已经符合它的基本结构：

- 根目录有 `app.py`
- 根目录有 `requirements.txt`
- 数据文件在 `data/`
- 说明文档在 `docs/`

### 部署步骤

1. 新建一个 GitHub 仓库。
2. 上传整个项目文件夹，但可以不上传缓存文件和运行输出。
3. 打开 Streamlit Community Cloud。
4. 选择 GitHub 仓库、分支和入口文件。
5. 入口文件填写：

```text
app.py
```

6. 点击部署，等待生成 `https://你的应用名.streamlit.app` 形式的网址。

## 建议上传到 GitHub 的文件

必须上传：

- `app.py`
- `requirements.txt`
- `.streamlit/config.toml`
- `src/`
- `data/`
- `docs/`
- `README.md`
- `proposal.docx`
- `user_manual.docx`

不建议上传：

- `__pycache__/`
- `.venv/`
- `outputs/test_run/`
- 临时渲染目录

## 部署后的注意事项

- 上传的样例 CSV 会随网站一起公开；不要放真实企业敏感数据。
- 当前版本不会把数据发送给外部 LLM，审计逻辑在 Python 中本地运行。
- 若未来接入真实大模型 API，应使用平台 Secrets 管理 API Key，不要写在代码里。
- 公网演示建议使用样例数据，不上传真实财务资料。

## 常见问题

### 页面能打开但报缺少模块

检查 `requirements.txt` 是否在项目根目录，且包含：

```text
pandas
python-docx
streamlit
```

### Streamlit Cloud 找不到入口文件

入口文件必须填写：

```text
app.py
```

### 公网部署后中文文件名下载异常

网站核心功能不受影响。若要更稳，可以把说明书和 proposal 另存为英文文件名后上传。

### 上传真实审计数据是否安全

不建议在公网演示站上传真实企业数据。课程展示应使用脱敏数据或样例数据。
