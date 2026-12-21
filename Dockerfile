FROM mcr.microsoft.com/playwright/python:v1.51.0-noble
WORKDIR /app
RUN pip install --no-cache-dir playwright==1.51.0
COPY app.py .
ENV PYTHONUNBUFFERED=1
CMD ["python","app.py"]
