# DeepSeek 真实图片观察

官方文档：https://api-docs.deepseek.com/guides/vision/

接口固定为 https://api.deepseek.com/chat/completions，模型 deepseek-flash。后端读取 DEEPSEEK_API_KEY，密钥不会发送给浏览器或写入记录。不采用未知代理地址。

在启动服务的终端中设置 DEEPSEEK_API_KEY，然后重启本项目服务（先停止原服务，再运行 sh start-local.sh）。密钥不要放进聊天或提交到仓库。

页面选择照片后，在“DeepSeek 图片观察”中确认外部发送并点击分析。这个调用不依赖本地猫脸检测成功。图片会移除元数据、校正方向、长边限制为 2048 后发送。

结果原样以纯文本展示，不补分、不生成可信度，不覆盖人工标注。返回来源、模型、请求编号和原图 SHA256；失败、超时、截断都明确报错，不回退到模拟结果。模型观察未经临床验证。

当前只通过模拟上游响应的接口测试；未配置密钥前不能声称已获得真实 DeepSeek 识别结果。
