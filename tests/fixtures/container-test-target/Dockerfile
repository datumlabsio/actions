# container-ci's `test-target`: a stage that runs tests and is never shipped.
#
# `test` comes first and the shipped stage comes LAST, because the last stage
# is the default target -- what build-scan scans and publish pushes. Nothing
# after `test` uses it (no FROM test, no COPY --from=test), so building the
# shipped image never builds this stage; the workflow refuses either mistake.
#
# A real caller's test stage is usually FROM a heavier image -- polaris's runs
# Playwright -- pinned by digest the same way. Here it is the same small base
# as container-ok, so self-test pulls nothing new.
FROM python:3.12-slim@sha256:2c941e860699f878900b0edc2403613c234d4b32eda3cc9fa7036991a2a63c4a AS test
WORKDIR /src
COPY app.py test_app.py ./
# An ARG is in the environment of the RUN below; see test_app.py.
ARG BREAK_THE_TEST=no
RUN python -m unittest -v test_app

# The shipped stage, with container-ok's rules: base pinned by digest, a
# numeric non-root user, no package-manager cache in the layer.
FROM python:3.12-slim@sha256:2c941e860699f878900b0edc2403613c234d4b32eda3cc9fa7036991a2a63c4a
RUN useradd --create-home --uid 10001 app
USER 10001
WORKDIR /home/app

COPY --chown=10001:10001 app.py .

CMD ["python", "app.py"]
