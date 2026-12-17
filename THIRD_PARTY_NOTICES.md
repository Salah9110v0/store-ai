# Third-party software

Store AI is released under the MIT License (see `LICENSE`). It ships with, or downloads, the following work by
others, each under its own license.

## Included in this repository

| What | Where | License |
| --- | --- | --- |
| [Chart.js](https://www.chartjs.org/) 4.4.1 | `web_ui/js/vendor/chart.umd.min.js` | MIT, © Chart.js contributors |
| [Cairo](https://github.com/Gue3bara/Cairo) font | `web_ui/assets/fonts/` | SIL Open Font License 1.1, text in `web_ui/assets/fonts/OFL.txt` |

## Downloaded separately

| What | How | License |
| --- | --- | --- |
| [Qwen3-4B](https://huggingface.co/Qwen/Qwen3-4B-GGUF) language model (`Qwen3-4B-Q4_K_M.gguf`) | You download it into `models/` (see the README) | Apache License 2.0, © Alibaba Cloud (Qwen team) |
| Python packages in `requirements.txt` (pywebview, llama-cpp-python, pandas, SQLAlchemy, fpdf2 and others) | `pip install -r requirements.txt` | Each package's own license |
