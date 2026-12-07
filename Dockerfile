FROM python:3.11-slim

WORKDIR /app

# 默认使用官方 PyPI；如需国内镜像，取消下面两行注释
# ENV PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ \
#     PIP_TRUSTED_HOST=mirrors.aliyun.com
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

EXPOSE 8010

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8010/healthz')" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
