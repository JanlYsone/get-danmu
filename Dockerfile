FROM python:3.11-slim

ARG PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL}

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY . .
RUN pip install .

# 配置文件与扫描状态库都放在 /root/.get_danmu，通过卷持久化
VOLUME ["/root/.get_danmu"]

ENTRYPOINT ["get-dm"]
CMD ["--watch"]
