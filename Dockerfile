# CHIRO API image (miniconda base).
# Builds the 'chiro' conda environment from environment.yml, then runs uvicorn
# as a non-root user. Secrets are provided at runtime via env vars, never baked in.

FROM continuumio/miniconda3:latest AS base

# Avoid interactive prompts and .pyc files; unbuffered logs for containers.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Create the conda environment first (leverages layer caching).
COPY environment.yml ./
RUN conda env create -f environment.yml && conda clean -afy

# Put the 'chiro' env's bin first for every later RUN/CMD, so `python` and
# `uvicorn` resolve to the app's interpreter without going through `conda run`
# (which would need write access to root-owned conda directories at runtime).
ENV PATH=/opt/conda/envs/chiro/bin:$PATH

# Copy the application source.
COPY . .

# Run as a non-root user (spec 25).
RUN useradd --create-home --uid 10001 chiro \
    && chown -R chiro:chiro /app
USER chiro

EXPOSE 8000

# Start the API. Migrations are run separately (see docker-compose / scripts).
CMD ["python", "-m", "uvicorn", "apps.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
