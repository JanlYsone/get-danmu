FROM python:3.11-slim

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY . .
RUN pip install .

# 配置文件与扫描状态库都放在 /root/.get_danmu，通过卷持久化
VOLUME ["/root/.get_danmu"]

ENTRYPOINT ["get-dm"]
CMD ["--watch"]
