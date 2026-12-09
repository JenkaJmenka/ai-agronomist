# RR-5 preflight: pretrained time-series models (ADR-029 §4)

Date: 2026-12-09. Machine: the agent worktree host (Linux, 4 CPU, no GPU). Proxy and CA settings used
as the environment sets them (`HTTPS_PROXY`, `PIP_CERT` / `REQUESTS_CA_BUNDLE` / `SSL_CERT_FILE` =
the session CA bundle). TLS verification was never disabled and the proxy was never unset.

**Outcome: (A).** Both packages install from the package index, but the model host
(`huggingface.co`) refuses every weight download for both candidates with
`403 Forbidden (agent proxy: no rule or network setting allows this host)`. The comparison (step 3)
did not run: the download is not allowed. No `foundation_model.json` / `.md` is committed.

---

## 1. Chronos-2

### (a) What the model's documentation says

Pages read (fetched 2026-12-09 with `curl`, HTTP 200):

- `https://raw.githubusercontent.com/amazon-science/chronos-forecasting/main/README.md` (project README)
- `https://raw.githubusercontent.com/amazon-science/chronos-forecasting/main/notebooks/chronos-2-quickstart.ipynb`
  ("Getting Started with Chronos-2", the notebook the README links for Chronos-2)
- The model card `https://huggingface.co/amazon/chronos-2` could **not** be read: the proxy refuses
  `huggingface.co` (HTTP 403, curl exit 56).

| Question | Documentation says | Where |
|---|---|---|
| Past-only covariates | Supported ("Past-only (real/categorical) covariates ✅" for Chronos-2) | quickstart notebook, capability table |
| Known-future covariates | Supported ("Known future (real/categorical) covariates ✅"; "Chronos-2 supports all covariate types natively"). In `predict_df`, columns present in both `df` and `future_df` are known-future covariates; in `predict_quantiles`, `past_covariates` (length `history_length`) and `future_covariates` (length `prediction_length`) | quickstart notebook, capability table and `predict_df` / `predict_quantiles` sections |
| Several target series | Supported: "Multivariate Forecasting ✅"; `target` may be 2-D `(num_variates, history_length)`; `target` in `predict_df` may name several columns; "Cross-learning across items ✅" (`cross_learning=True`) | quickstart notebook; README ("zero-shot support for univariate, multivariate, and covariate-informed forecasting tasks") |
| Context length | "Max. Context Length 8192". Neither page read names a *recommended* context length; only the maximum | quickstart notebook, capability table |
| Model ID | `amazon/chronos-2` (120M parameters) | README, predecessor-models table |

Note from the README: the package's current major version is 3.0 and its authors now recommend
Chronos-3 over Chronos-2. ADR-029 §4 names Chronos-2, so Chronos-2 is the candidate here.

### (b) Install and weight download

Scratch environment outside the repository: `/tmp/rr5_chronos_venv`; Hugging Face cache `/tmp/rr5_hf_cache`.

```console
$ python3 -m venv /tmp/rr5_chronos_venv
exit status 0

$ /tmp/rr5_chronos_venv/bin/pip install "chronos-forecasting>=2.0"
exit status 0
# last lines:
Successfully installed ... chronos-forecasting-3.0.0 ... huggingface_hub-2.6.0 ... torch-2.15.0 ... transformers-5.27.0 ...
[notice] A new release of pip is available: 26.2.2 -> 26.3

$ cd /tmp/rr5_scripts && HF_HOME=/tmp/rr5_hf_cache /tmp/rr5_chronos_venv/bin/python -I -c \
    "from chronos import Chronos2Pipeline; p = Chronos2Pipeline.from_pretrained('amazon/chronos-2', device_map='cpu'); print('loaded', type(p).__name__)"
exit status 1
# last lines:
  File "/tmp/rr5_chronos_venv/lib/python3.13/site-packages/httpx2/_transports/default.py", line 112, in map_httpcore_exceptions
    raise mapped_exc(message) from exc
httpx2.ProxyError: 403 Forbidden (agent proxy: no rule or network setting allows this host)

$ curl -sS -I https://huggingface.co/amazon/chronos-2/resolve/main/config.json
exit status 56
curl: (56) CONNECT tunnel failed, response 403
HTTP/1.1 403 Forbidden (agent proxy: no rule or network setting allows this host)
```

Result: package installs; **weights refused** (host `huggingface.co`, proxy policy 403).

---

## 2. TimesFM

### (a) What the model's documentation says

Pages read (fetched 2026-12-09 with `curl`, HTTP 200):

- `https://raw.githubusercontent.com/google-research/timesfm/master/README.md` (project README)
- `https://raw.githubusercontent.com/google-research/timesfm/master/timesfm-forecasting/SKILL.md`
  (the project's own usage guide, linked from the README)
- The model card `https://huggingface.co/google/timesfm-2.5-200m-pytorch` could **not** be read:
  proxy 403 on `huggingface.co` (curl exit 56).

The README lists two current lines with different licences, so both are recorded:

| Question | TimesFM 3.0 (`google/timesfm-3.0-pytorch`) | TimesFM 2.5 (`google/timesfm-2.5-200m-pytorch`) |
|---|---|---|
| Past-only covariates | Supported: "native support for past-only and past-and-future dynamic covariates"; `past_only_covariates` argument (README, "Update — August 2026" and "Multivariate Forecasting with Covariates") | Through XReg: `forecast_with_covariates(dynamic_numerical_covariates=..., ...)`, needs `pip install timesfm[xreg]` (scikit-learn and JAX). XReg is an external regression combined with the forecast (`xreg_mode="xreg + timesfm"` or `"timesfm + xreg"`), not native to the network. SKILL.md: "dynamic covariates need values for BOTH context AND forecast windows", i.e. XReg dynamic covariates must be known over the horizon (README "Update - Oct. 29, 2025"; SKILL.md "Forecast with Covariates (XReg)") |
| Known-future covariates | Supported: `past_future_covariates` of length context + horizon (README) | Through XReg, as above (values over context and horizon required) |
| Several target series | Supported: "Native Multivariate ... Forecasting"; target `(num_variates, context_length)`, one joint forecast per variate (README) | Batch of independent univariate series (`inputs=[...]`; "batch-forecast hundreds or thousands of series"); SKILL.md points to `statsmodels` for multivariate VAR, so no joint multivariate forecast (SKILL.md) |
| Context length | README examples use 128-512; contexts above 15,360 are truncated. No recommended value stated | "up to 16,384"; examples and CLI use `max_context=1024` / `--context-length 1024`; "Set to match your longest historical window" (SKILL.md) |
| Licence of weights | `timesfm-non-commercial-license-v1.0`: "restricted to non-commercial, non-production use" (README) | Apache-2.0 (README) |

SKILL.md calls 2.5 "recommended" for the PyPI package. The README calls 3.0 the latest. The weight
download was tried for both.

### (b) Install and weight download

Scratch environment outside the repository: `/tmp/rr5_timesfm_venv`; Hugging Face cache `/tmp/rr5_hf_cache`.

```console
$ python3 -m venv /tmp/rr5_timesfm_venv
exit status 0

$ /tmp/rr5_timesfm_venv/bin/pip install "timesfm[torch]"
exit status 0
# last lines:
Successfully installed ... huggingface_hub-2.6.0 ... safetensors-0.8.0 ... timesfm-3.0.2 torch-2.15.0 ...
[notice] A new release of pip is available: 26.2.2 -> 26.3

$ cd /tmp/rr5_scripts && HF_HOME=/tmp/rr5_hf_cache /tmp/rr5_timesfm_venv/bin/python -I -c \
    "import timesfm; m = timesfm.TimesFM_2p5_200M_torch.from_pretrained('google/timesfm-2.5-200m-pytorch'); print('loaded', type(m).__name__)"
exit status 1
# last lines:
  File "/tmp/rr5_timesfm_venv/lib/python3.13/site-packages/httpx2/_transports/default.py", line 112, in map_httpcore_exceptions
    raise mapped_exc(message) from exc
httpx2.ProxyError: 403 Forbidden (agent proxy: no rule or network setting allows this host)

$ cd /tmp/rr5_scripts && HF_HOME=/tmp/rr5_hf_cache /tmp/rr5_timesfm_venv/bin/python -I -c \
    "from huggingface_hub import snapshot_download; snapshot_download('google/timesfm-3.0-pytorch')"
exit status 1
# last lines:
    raise mapped_exc(message) from exc
httpx2.ProxyError: 403 Forbidden (agent proxy: no rule or network setting allows this host)

$ curl -sS -I https://huggingface.co/google/timesfm-2.5-200m-pytorch/resolve/main/config.json
exit status 56
curl: (56) CONNECT tunnel failed, response 403
HTTP/1.1 403 Forbidden (agent proxy: no rule or network setting allows this host)
```

Result: package installs; **weights refused** (host `huggingface.co`, proxy policy 403).

---

## 3. Consequence for RR-5

- Step 3 (zero-shot comparison on the 12 test weeks) **did not run**: the environment does not allow
  the weight download for either candidate. This was not worked around (no mirror, no other host, no
  proxy or TLS change).
- Step 2 is committed: `tests/research/foundation/forecast_detector.py` (`ForecastResidualDetector`
  on a forecaster interface) with its tests on a fake forecaster. It needs no pretrained package.
- What the adapter would do with each candidate, from the documentation above: both take covariates,
  so covariates would be passed (Chronos-2 natively, past and known-future; TimesFM 2.5 only through
  XReg with known-future values, TimesFM 3.0 natively). Context length: Chronos-2's pages state only
  the maximum (8192), not a recommended value; that would have to be settled before a run.
- **To reproduce the refusal** (verifier): the Chronos-2 command above in §1(b), with the scratch
  environment installed by the two commands before it, or the one-line `curl -sS -I` probe.
- To run step 3 later, `huggingface.co` (model files) must be allowed for the run, or the weights
  supplied as local files. That decision is outside this task.
