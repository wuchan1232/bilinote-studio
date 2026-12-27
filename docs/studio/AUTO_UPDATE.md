# 应用内自动更新

BiliNote Studio 桌面版可以在「设置 → 关于与状态 → 检查更新」里直接下载并安装新版本，不用再去发布页手动下载。这个功能用的是 Tauri 官方的 `tauri-plugin-updater`：安装包用你自己的私钥签名，应用里内置对应的公钥，下载下来的安装包签名对不上就拒绝安装。

默认构建不会启用它。只有打包时传了公钥（`--updater-pubkey`）的安装包才带更新功能；开发版和没有签名的构建照常运行，「关于」页仍然只显示「前往发布页」。

## 一次性准备：生成签名密钥

在 `BillNote_frontend` 目录运行：

```
pnpm exec tauri signer generate -w <仓库外的目录>/bilinote-updater.key
```

它会让你设一个密码，然后生成两个文件：

- `bilinote-updater.key`：私钥。**不要提交到仓库，不要发给任何人**，放在仓库外面，并另外备份一份。
- `bilinote-updater.key.pub`：公钥。可以公开，打包时用。

私钥丢了的话，已经装好的版本就再也收不到更新，只能让用户手动重装一个换了新公钥的版本。所以备份很重要。

## 打包带更新功能的安装包

打包前在当前终端设置两个环境变量（只在这个终端里有效，不要写进仓库里的任何文件）：

```
set TAURI_SIGNING_PRIVATE_KEY=<私钥文件路径，或者私钥文件的内容>
set TAURI_SIGNING_PRIVATE_KEY_PASSWORD=<生成密钥时设的密码>
```

然后在原来的 `desktop` 步骤后面加上公钥参数，按需加上更新说明：

```
python tools/build_studio_installer.py desktop <原来的参数> ^
  --updater-pubkey <目录>/bilinote-updater.key.pub ^
  --updater-notes <目录>/更新说明.txt
```

- 没设置 `TAURI_SIGNING_PRIVATE_KEY` 时脚本会在开始编译前直接报错，不会白跑一遍。
- `--updater-notes` 是可选的纯文本文件，内容会显示在「关于」页的新版本说明里。
- `--updater-endpoint` 默认是 `https://github.com/wuchan1232/bilinote-studio/releases/latest/download/latest.json`，一般不用改。

输出目录里除了安装包，还会多出签名和更新清单：

| 文件 | 用途 |
| --- | --- |
| `BiliNote-Studio-<版本>-windows-x64-setup.exe` | 安装包（和以前一样） |
| `BiliNote-Studio-<版本>-windows-x64-setup.exe.sig` | 安装包签名 |
| `latest.json` | 更新清单，应用就是读它来判断有没有新版本 |

`build-result.json` 里的 `updater` 字段会记下签名、清单和下载地址。

## 发布

在 GitHub 上建 `v<版本>` 的 Release，把上面三个文件都传上去：

1. 先传安装包和 `.sig`。
2. 最后传 `latest.json`。`latest.json` 里的下载地址指向 `releases/download/v<版本>/BiliNote-Studio-<版本>-windows-x64-setup.exe`，所以安装包的文件名不能改。

注意：

- 应用读的是「最新正式版」Release 里的 `latest.json`。预发行版（pre-release）不会被当作最新版，用户收不到。
- 推送标签和创建 Release 仍然按 RELEASING.md 的要求，需要明确的发布授权。

## 用户那边看到什么

1. 打开「设置 → 关于与状态」，点「检查更新」。
2. 有新版本时会出现「下载并安装 v<版本>」按钮，点了以后显示下载进度。
3. 下载完成后，应用先停掉后台服务，再自动关闭，安装程序以静默模式安装新版并重新打开应用。

安装程序原本会在应用还开着时直接报错（「请先从托盘退出…」）。现在它会先等最多 10 秒，等应用自己退出，这样自动更新不会被这个检查挡住。用户手动运行安装包时，如果应用一直开着，等 10 秒后还是会看到原来的提示。

## 第一次启用时

0.6.2 及之前的版本里没有更新组件，所以第一个带更新功能的版本需要用户手动安装一次。从那以后的版本就都能在应用里直接更新了。
