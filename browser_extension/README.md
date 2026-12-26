# BiliNote Studio 浏览器扩展

适用于支持 Manifest V3 的 Chrome / Edge 120 及以上版本，无需构建，固定官方扩展 ID 为 `anpglefhaoedippfpgjmjkeoefnpaloa`。

1. 安装新版 BiliNote Studio Windows 安装包（会自动为当前用户的 Chrome / Edge 注册本机原生消息通道 `com.bilinote.studio`），或在桌面端「设置 → 连接与集成 → 浏览器扩展」点击「启用免配直连」。
2. 在扩展管理页开启开发者模式，选择“加载已解压的扩展程序”，选中包含 `manifest.json` 的目录。
3. 保持桌面端运行，点击扩展图标即可**免配自动直连**（顶部亮绿灯「已直连」），无需手动输入端口、扩展 ID 或令牌。
4. 在 B 站或 YouTube 视频页打开弹窗，可查看是否已收录并一键加入桌面端蒸馏队列；若需连接自定义端口，也可展开「连接」改用手动配对码。

离线测试（Node.js 22.7 以上）：在项目根目录运行 `node --test browser_extension/test/extractors.test.mjs browser_extension/test/background.test.mjs`。
