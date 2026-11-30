FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
RUN useradd --system --uid 10001 alertfold && mkdir /app/data && chown alertfold:alertfold /app/data
USER alertfold
EXPOSE 8000
CMD ["uvicorn", "--factory", "alertfold.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
