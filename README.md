# 固始生活速报

每天采集固始本地新闻，用 OpenRouter 整理成约 7 条短稿。每条附原文链接，新闻之后留一个「历史上的今天」。网页预览沿用史河照片、刊头和可跳转的目录。

## 放到 GitHub

1. 把项目文件放到仓库默认分支的根目录，保留 `.github/workflows/digest.yml`。
2. 在仓库的 **Settings → Secrets and variables → Actions** 添加 `OPENROUTER_API_KEY`。[GitHub Actions Secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) · [OpenRouter 免费模型](https://openrouter.ai/openrouter/free)
3. 在 **Actions → Gushi Life Digest → Run workflow** 手动跑一期。正式采集使用默认选项。定时任务每天北京时间 07:17 触发。[GitHub Actions 定时任务](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)

每次运行的 **Artifacts** 里有一个 `gushi-digest-…` 压缩包。解压后打开 `preview.html` 看完整排版，打开 `wechat.html` 复制正文，读 `review.md` 核对各篇的链接和模型引用的原文片段。`cover.jpg` 是当期封面，`edition.json` 供公众号草稿接口使用。

正式稿按刊期在固始实景照片中轮换，同一天重跑使用同一张。照片的署名、拍摄年份和许可随稿附上。可以在 [封面清单](assets/covers.json) 中补充照片，样刊使用原来的史河照片。

## 本地预览 12 月 15 日样刊

```sh
python -m pip install -r requirements.txt
python digest.py --demo
```

用浏览器打开 `dist/preview.html` 或 `dist/wechat.html`。`--demo` 固定使用这期的七条新闻和历史栏目。去掉 `--demo` 即可在本地采集，OpenRouter 密钥从环境变量 `OPENROUTER_API_KEY` 读取。

## 日常采集与编稿

公开栏目放在 `sources.json`。默认读取河南县域经济网信阳频道、大河财立方固始频道、河南省政府采购网固始分网、国际在线河南频道和教育在线河南站，查看最近七天有日期、有正文的稿件。

OpenRouter 从候选报道中选材、起标题、写正文，附上一段可以回查的原文。刊头已交代报道范围，新闻标题直接写事情，必要时保留完整专名。程序从采集结果填入原文地址，模型整理的正文进入草稿。当天可用内容不足时，按实际条数出稿。密钥缺失或模型暂时不可用时，`review.md` 仍保留采集到的原文线索。

想优先收录某条消息，可在 `inbox.json` 添加核对后的短稿。每条填 `title`、`posted_on`、`source`、`url` 和 `paragraphs`，重点稿填 `"lead": true`，字段可参考 `demo.json`。手动运行的 `notice_text` 和 `notice_url` 可提交海报或通知线索，整理结果放在核对稿。

正文末尾有一条「历史上的今天」。程序按出刊日期的月日，从中文维基百科的大事记里抽取一件往年发生的事，并附出处。同一天的候选条目相同时，重跑会抽到同一条。

现有只填 `text` 的稿件也可直接导出。停供和限时活动仍可填写 `start`、`end` 和 `cancelled`。安排发生变动时更新同一个 `id`。政务公告和现场报道各自以原文能确认的进展为准。

## 同步到公众号草稿箱

生成的 `wechat.html` 可以复制到公众号后台。要从 Actions 自动同步，先为有草稿接口权限的公众号准备以下设置。

- 在仓库 Secrets 添加 `WECHAT_APP_ID` 和 `WECHAT_APP_SECRET`。同步时会用当期的 `cover.jpg` 上传永久素材，再用返回的素材 ID 创建草稿。[微信上传永久素材接口](https://developers.weixin.qq.com/doc/subscription/api/material/permanent/api_addmaterial.html)
- 在仓库 Variables 设置 `WECHAT_RUNNER_LABEL`，填能访问公众号接口的 runner 标签。将该 runner 的固定公网出口加入公众号 IP 白名单。[公众号网络出口配置](https://cloud.tencent.cn/document/product/1301/100187)

设置完成后，定时运行会同步当期草稿。手动运行时勾选 `sync_wechat_draft` 可测试同步。需要至少一条本地新闻和历史栏目都已生成。草稿箱已有同标题时保留那一份，方便继续编辑。发表在公众号后台操作。[微信新增草稿接口](https://developers.weixin.qq.com/doc/subscription/api/draftbox/draftmanage/api_draft_add.html)

也可以在符合公众号 IP 白名单的电脑上设置上述两个 `WECHAT_` 环境变量，解压正式稿件后手动同步。`edition.json` 和 `cover.jpg` 放在同一目录。

```sh
python wechat_draft.py dist/edition.json
```

## 编辑参考

[taste-skill](https://github.com/Leonxlnx/taste-skill) · [avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing)
