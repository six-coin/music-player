# 架构

本项目遵循 Python 桌面项目执行标准（下称 `reference.md`；它与其它本地工具共用一份，放在工具箱目录里，不随本仓库分发）。本文写「为什么这样分层、数据怎么流、哪些约定不能破」；操作步骤见 [readme/zh-CN.md](readme/zh-CN.md)，字段级的配置说明见 [configuration.md](configuration.md)。

## 1. 目标与约束

一句话：三个进程共用一个 JSON 音乐库，管理器写、播放器只读，界面全部是静态 HTML + 无框架 JS。

| 约束                                          | 原因                                                               | 谁在守                                                                                                    |
|-----------------------------------------------|--------------------------------------------------------------------|-----------------------------------------------------------------------------------------------------------|
| `core` 不导入任何界面库                       | 队列与自适应要能被纯 pytest 覆盖，也要能被三个入口共用             | `test_source_hygiene.py::test_core_has_no_ui_imports`                                                     |
| `system` 不导入界面库                         | 系统能力是基础设施，不该知道谁在调用                               | `test_source_hygiene.py::test_system_has_no_ui_imports`                                                   |
| 工作目录钉在程序目录                          | cwd 会影响相对路径、文件对话框与第三方库的临时文件，只许在一处定死 | `test_source_hygiene.py::test_working_directory_is_pinned_in_one_place`                                   |
| 入口文件 < 30 行                              | 装配集中在一处                                                     | `test_source_hygiene.py::test_manager_entry_stays_thin`、`::test_player_entry_stays_thin`                 |
| player 不写 `library.json` / `playlists.json` | 播放器不是编辑器；两个进程同时改库必然丢数据                       | `test_player_api.py::test_player_leaves_library_untouched`                                                |
| 队列永远是完整歌单                            | 队列是承诺，不是装饰                                               | `test_player_session.py::test_queue_shows_the_whole_playlist_with_states`                                 |
| 两份 `styles.css` 的设计令牌一致              | 两个窗口必须看起来是同一个程序                                     | `test_player_api.py::test_ui_tokens_match`                                                                |
| 非法参数不抛异常                              | 网页收到 Python traceback 是最难排查的一类故障                     | `test_player_api.py::test_invalid_arguments_do_not_raise`、`test_api.py::test_invalid_section_is_ignored` |
| 两份语言包同键同占位符                        | 缺键会在界面上露出键名                                             | `test_i18n.py::test_every_locale_has_the_same_keys`、`::test_placeholders_match_the_default_language`     |

## 2. 目录结构

```
Music Player/
├─ manager.bat / player.bat / simple.bat    启动（根目录只有 .bat，没有可双击的 .py/.pyw）
├─ app/
│  ├─ entries/                              入口薄壳：塞 sys.path、设任务栏身份、调 main()
│  │  ├─ manager.pyw
│  │  ├─ player.pyw
│  │  └─ simple.py
│  ├─ paths.py                              全部绝对路径的唯一来源
│  ├─ errors.py                             异常类型（AppError 基类 + 4 个子类）
│  ├─ models.py                             数据结构、归一化、字段校验
│  ├─ settings.py                           设置读写、夹取、原子写、跨进程读改写
│  ├─ keymap.py                             快捷键的规范写法、三端默认绑定、控制台字节
│  ├─ i18n.py                               语言包扫描、查表、占位符
│  ├─ logging_setup.py                      标准库 logging 配置、致命错误弹窗
│  ├─ core/
│  │  ├─ library.py                         作者 / 标签组 / 歌曲的读写与查询
│  │  ├─ playlists.py                       歌单读写、条件解析（带环检测）
│  │  ├─ adaptation.py                      跳过概率与记录串的纯函数
│  │  ├─ stats.py                           每个歌单一份统计，锁内读改写
│  │  ├─ totals.py                          歌曲级总播放次数，全库一份
│  │  ├─ importer.py                        导入流水线：准备（重活）+ 提交（轻活）
│  │  ├─ source.py                          换源与删除，失败回滚
│  │  ├─ integrity.py                       完整性检查与按类别修复
│  │  ├─ queue.py                           一轮的播放顺序（洗牌与接缝）
│  │  ├─ player_session.py                  player 的状态机：当前曲、轮次、pin、命令
│  │  ├─ naming.py                          文件名清洗与「歌名 - 作者」解析
│  │  ├─ pomodoro.py                        番茄钟的读写与全部编辑动作（锁内读改写）
│  │  ├─ pomodoro_models.py                 番茄钟的数据结构、常量、校验与默认模式
│  │  ├─ pomodoro_sessions.py               番茄钟播放记录：只追加的一份历史
│  │  └─ pomodoro_media.py                  背景 / 提示音 / 环境音的导入预处理
│  ├─ version.py                           从 pyproject.toml 读版本
│  ├─ bootstrap.py                         迁移、首次运行、重启、提示框
│  ├─ system/
│  │  ├─ atomic.py                          JSON 原子读写
│  │  ├─ filelock.py                        跨进程文件锁
│  │  ├─ ffmpeg.py                          ffmpeg / ffprobe 调用
│  │  ├─ recycle.py                         Windows 回收站
│  │  ├─ single_instance.py                 命名互斥量
│  │  ├─ theme.py                           系统主题读取
│  │  ├─ launcher.py                        用正确的解释器拉起另一个入口
│  │  ├─ media_server.py                    带 Range 的本地媒体服务
│  │  ├─ ui_server.py                       界面静态服务（ES Module 同源加载）
│  │  └─ vlc.py                             simple 的播放器适配器
│  ├─ cli/                                  simple 的界面：console 输入、render 绘制、simple 编排
│  ├─ ui/manager/                           api.py（薄门面）+ core.py + snapshot.py + services/ + pomodoro_api.py + app.py + index.html + styles.css + js/
│  ├─ ui/player/                            同上，多一个 player.json 的读写
│  ├─ ui/media.py                           按目录复用本地媒体服务（番茄钟资源走这里）
│  └─ locales/                              zh-CN.json / en-US.json
└─ tests/                                   test_*.py
```

运行期文件不在仓库里：数据目录、本地目录、临时目录都由 `paths.py` 指向系统位置，见 2.5。

界面没有构建步骤，但脚本是原生 **ES Module**：每个文件用 `import`/`export` 显式声明依赖，`index.html` 只加载一个入口 `js/main.js`。浏览器不允许从 `file://` 跨文件 import（CORS），所以两个窗口都由 `system/ui_server.py` 提供的本机静态服务加载（只监听 127.0.0.1、路径带一次性令牌、以 `app/ui` 为根），页面与 `shared.js` 同源。

| 目录            | 文件                                                                                        | 职责                                                             |
|-----------------|---------------------------------------------------------------------------------------------|------------------------------------------------------------------|
| `ui/shared.js`  | `shared.js`                                                                                 | 两页共用：选择器、JS 桥、文案、格式化、主题、Toast、键位、下拉框、拖拽排序、任务轮询 |
| `ui/manager/js` | `core.js`                                                                                   | 页面状态字段、快照边界、视图保持、管理器快捷键                   |
|                 | `navigation.js`                                                                             | 分区跳转与「当前选中项」                                         |
|                 | `ui-widgets.js`                                                                             | 自绘下拉框、拖拽排序、右键菜单、弹窗                             |
|                 | `render-*.js`                                                                               | 六个分区与设置页的渲染，`apply()` 是总入口；设置页拆为骨架 / 分页 / 关于，番茄分区拆为入口 / 总览 / 详情 / 资源 |
|                 | `stats.js` / `integrity.js` / `import.js`                                                   | 统计抽屉、完整性报告、导入与批量向导                             |
|                 | `actions-*.js`                                                                              | 用户动作：编辑、删除、换源、批量、试听                           |
|                 | `events-*.js`                                                                               | 四组事件绑定，`main.js` 里的 `bindEvents()` 汇总                 |
| `ui/player/js`  | `core.js` / `render.js` / `playback.js` / `picker.js` / `events.js` / `main.js`             | 页面状态、渲染、播放执行、选歌弹窗、事件、启动                   |
|                 | `pomodoro-state.js` / `pomodoro-audio.js` / `pomodoro.js` / `pomodoro-render.js`            | 计时状态机、音频（环境音 / 提示音 / 淡化）、舞台与退出流程、番茄详情渲染 |

渲染函数只负责把快照拼成 DOM/HTML；停掉过期内嵌试听、给新滑杆绑滚轮、拉取歌曲统计这类副作用放在调用层（`renderPomodoros` / `apply` 之后的 `loadActiveMusicStats`），不在拼 HTML 的代码里顺手改全局状态。

## 2.5 路径、版本与首次运行

| 位置     | 内容                                           | 默认                                   |
|----------|------------------------------------------------|----------------------------------------|
| 程序目录 | 代码与文档                                     | 仓库根目录                             |
| 数据目录 | 音乐库、歌单、统计、设置、播放器状态、`music/` | `%PROGRAMDATA%\six-coin\music-player`  |
| 本地目录 | `logs/`、`locks/`、`data-dir.txt`              | `%LOCALAPPDATA%\six-coin\music-player` |
| 临时目录 | 清洗音频、换源的中间文件                       | `%TEMP%\six-coin\music-player`         |

- 数据目录可改：设置页当场校验落点（建目录 + 写一次探针文件），通过后写 `data-dir.pending`，**下次启动**把旧目录的内容搬过去再改 `data-dir.txt`；落点恒以项目代号结尾，`paths.normalize_data_dir()` 负责补齐。`paths.resolve_user_path()` 的相对路径以数据目录为基准。
- 搬迁对**只读文件**同样有效：跨盘搬运时 `shutil.move` 是「复制 + 删源」，删只读文件会得到「拒绝访问」，所以 `paths._move_item()` 失败时先清掉只读位再搬一次（`_clear_read_only()` 递归处理整棵目录树）。用户的音乐库里这类文件很常见——从光盘、别人机器上拷来的音频与封面。
- 搬迁结果写进 `paths.MIGRATION`（`none` / `same` / `nested` / `done` / `failed`，附搬了多少项、哪些没搬成），快照里的 `data_dir_status` 把它交给设置页；输入框下面那一行据此显示「重启后生效」「已迁移 N 项」或默认说明。
- 启动时 `paths._reconcile_data_dir()` 只做一件事：有 `data-dir.pending` 就把旧目录的内容搬到那里并改指针；没有标记就什么都不做。
- 统计与设置的锁文件放本地目录（`paths.lock_for()`），不跟数据混在一起。
- 版本号只有 `pyproject.toml` 一处，`app/version.py` 读它。
- 首次运行：`bootstrap.is_first_run()` 看数据目录里有没有 `settings.json`；player / simple 首次启动会拉起管理器（带 `--redirected-from`），管理器依次弹语言、使用说明，最后解释「你打开的不是这个程序」。
- 三个入口各持一个 `Local\MusicPlayer*` 互斥量。管理器与播放器重复启动时**只**把已有窗口提到前面（提不到也不弹框）；`simple.py` 没有窗口，重复启动打印一行说明后退出。
- 管理器设置页的「立即重启」走「关窗 → 释放锁 → 拉新进程」：数据目录的搬迁只发生在启动早期，重开窗口搬不动。

### 任务栏身份（AppUserModelID）

Windows 按 AppUserModelID 分组任务栏按钮。`.venv\Scripts\pythonw.exe` 只是一个 256 KB 的
venv 重定向器，五个工具里那份文件逐字节相同，真正跑界面的是同一个
`D:\Program Files\Python311\pythonw.exe`；不设显式身份时，五个程序的窗口会被并成一个按钮。

`app/system/appid.py` 的 `claim(entry)` 把身份设成 `SixCoin.MusicPlayer.<入口>.<pid>`：

- `manager.pyw` 与 `player.pyw` 在模块**顶层**各调一次，早于 `bootstrap`、
  `logging_setup`、`webview.create_window` 以及任何 MessageBox。设过之后本进程再改无效。
- 进程号让每个实例各占一个按钮；带进程号的身份不能固定到任务栏。本项目不需要固定。
- `simple.py` 是控制台入口，没有窗口，不设。
- 调用失败静默跳过，最坏结果是回到「所有 Python 程序并成一个按钮」的老样子。

## 3. 分层与依赖方向

```
manager.pyw   player.pyw   simple.py          （app/entries/ 下的入口）
      │            │           │
      ▼            ▼           ▼
 ui/manager    ui/player     cli/simple        界面层
      │            │           │
      └────────────┴─────┬─────┘
                         ▼
                       core                   纯逻辑
                         │
        ┌────────────────┴────────────────┐
        ▼                                 ▼
  models / settings / errors / i18n / paths   system
```

只朝下，没有反向依赖。判断一个函数放哪层，问一句：**它需要知道「用户看到什么」吗？** 需要就是 ui，不需要就是 core；要跟操作系统打交道就是 system。

`core` 里的例外只有一处：`player_session` 通过注入的 `Hooks` 询问「文件在不在」「要不要跳过」，自己不认识文件系统与统计。

## 4. 数据模型

七份数据（库、歌单、统计、总播放次数、播放器状态、番茄钟配置、番茄钟播放记录）+ 一份设置，字段级说明见 [configuration.md](configuration.md)。

| 文件                                | 内容                                   | 谁写                                    |
|-------------------------------------|----------------------------------------|-----------------------------------------|
| `<数据目录>/library.json`           | 作者、标签组、歌曲（实体）             | manager                                 |
| `<数据目录>/playlists.json`         | 歌单（引用）与默认歌单                 | manager                                 |
| `<数据目录>/stats/<uid>.json`       | 每个歌单的自适应记录                   | manager、player、simple                 |
| `<数据目录>/totals.json`            | 歌曲级总播放次数                       | manager、player、simple                 |
| `<数据目录>/settings.json`          | 设置，六个分节                         | manager 写全部，player 只写 `player` 节 |
| `<数据目录>/player.json`            | 窗口尺寸、队列开合                     | player                                  |
| `<数据目录>/pomodoro.json`          | 番茄钟、时长模式、资源登记、统计、偏好 | manager、player（后者只写时长与偏好）   |
| `<数据目录>/pomodoro-sessions.json` | 每一轮完整番茄钟的播放记录             | player（只追加），manager 只读          |

**为什么必须分开存：**

1. **库与歌单分开**：歌单是引用，库是实体。换源时只动库里的 `md5` 与歌单里的引用，两边职责清楚。
2. **统计单独成文件**：player 与 simple 会高频写统计，写 `library.json` 会把整个库置于并发风险中；一个歌单一份文件还能让损坏只影响一个歌单。
3. **设置单独一份**：三端都读，谁都不该为了读一个音量值去解析整个音乐库。
4. **`player.json` 独立**：窗口尺寸是 player 私有的界面状态，不该进三端共享的 `settings.json`。
5. **总播放次数单独一份**：它是全库一份、只受一个总开关控制；混进按歌单分的统计里，清空某个歌单的自适应就会把它一起洗掉。
6. **番茄钟单独一份**：它和音乐库没有外键关系（歌单只按 uid 引用），资源文件也归它自己管；混进 `settings.json` 会让三端共享的设置文件跟着变重，而混进 `library.json` 又会把「听歌」和「计时」两件事绑在一次写入里。
7. **播放记录再单独一份**：它只追加、永不改写，条数随时间无限增长；混进 `pomodoro.json` 会让「改一个音量」变成重写几千条历史，也让损坏的代价从一个开关变成整份配置。manager 只读它，player 只写它，两边都不需要对方的锁。

**路径不存进数据。** 文件位置恒为 `<数据目录>/music/{md5}.{ext}`，由 `paths.music_path()` 推导。这样移动程序目录、改盘符都不会让记录失效。

**歌曲身份是内容的 MD5**，不是文件名。清洗开启时算的是清洗产物的 MD5，所以同一首歌的不同标签版本会得到同一个身份。

## 5. 模块职责

| 模块                | 只做                                                      | 不做                         |
|---------------------|-----------------------------------------------------------|------------------------------|
| `paths`             | 由 `__file__` 推导绝对路径、解析配置里的相对路径          | 不判断文件是否存在、不建目录 |
| `settings`          | 读盘、夹取、合并、原子写                                  | 不缓存界面状态               |
| `keymap`            | 认快捷键写法、给默认值、控制台字节映射                    | 不读设置、不响应按键         |
| `models`            | 结构、归一化、校验、`to_dict` 只输出约定键                | 不读写文件                   |
| `i18n`              | 扫目录、查表、填占位符                                    | 不关心调用者是谁             |
| `library`           | 实体读写与查询、引用统计                                  | 不解析歌单、不判约束是否阻断 |
| `playlists`         | 歌单读写、条件求值、环检测                                | 不写统计、不碰界面           |
| `adaptation`        | 概率公式、记录串的追加与截断                              | 不读文件                     |
| `stats`             | 一歌单一文件，锁内读改写                                  | 不算概率                     |
| `totals`            | 全库一份的总播放次数，锁内读改写                          | 不算概率、不按歌单分         |
| `importer`          | 准备（清洗、MD5、时长）与提交（落盘、写库）两段           | 不弹窗、不报进度             |
| `source`            | 换源与删除的多文件事务，失败回滚                          | 不判断该不该做               |
| `integrity`         | 检查与按类别修复；深检额外重算 MD5、用 ffprobe 查码率虚标 | 不做二次确认                 |
| `queue`             | 一轮怎么排（洗牌、接缝、按名排序）                        | 不知道「播到哪」             |
| `player_session`    | 当前歌单、轮次、索引、模式、pin、命令                     | 不读文件、不碰文案与界面     |
| `pomodoro_models`   | 番茄钟的 dataclass、常量、归一化与校验                    | 不读写文件                   |
| `pomodoro`          | 番茄钟配置与统计的锁内读改写、资源引用与排序              | 不转码、不碰界面             |
| `pomodoro_sessions` | 播放记录的追加与读取，一份文件、一把锁                    | 不判断该不该记、不解析名称   |
| `pomodoro_media`    | 背景 / 提示音 / 环境音的转码、取段、交叉淡化              | 不登记、不写 JSON            |
| `ui/manager/api.py` | 网页入口薄门面：一行转发到领域服务，导出等窗口相关动作    | 不直接操作存储、不写业务规则 |
| `ui/manager/core.py` | 管理器共享状态、生命周期、任务表、对话框与快照入口        | 不实现具体领域动作           |
| `ui/manager/snapshot.py` | 快照组装与磁盘扫描缓存（库/歌单修订号 + 目录签名）     | 不修改库、不执行业务动作     |
| `ui/manager/services/` | 按领域拆开的服务：歌曲与自适应、标签作者、歌单、任务、系统 | 通过 `ManagerCore` 拿共享状态 |
| `ui/manager/pomodoro_api.py` / `ui/player/pomodoro_api.py` | 番茄钟组合服务（显式 Host Protocol） | 不继承宿主类、不猜 `self` 属性 |
| `ui/*/app.py`       | 建窗口、算尺寸、主题落地、关闭保存                        | 不碰业务                     |
| `js/render-*`       | 把快照画成 DOM（纯渲染）                                  | 不决定播哪首、不改业务数据、不做异步副作用 |
| `js/playback`       | 执行 `command`、统计真实播放秒数                          | 不决定播哪首                 |

## 6. 关键流程

### 6.1 导入

```
选文件 → 校验后缀 → [清洗] → 算 MD5 → 读时长      ← 准备（锁外，秒级）
                    ↓
            落盘 <数据目录>/music → 写内存库 → 存盘   ← 提交（锁内，毫秒级）
```

分两段是为了并发：管理器用一个后台线程导入，界面线程同时还要出快照。准备阶段不持锁，提交阶段持锁——既不长时间挡住界面，也不会让别的线程撞上「字典在迭代时被改变」。`importer.prepare_import()` / `commit_import()` 是两个入口，`import_file()` 把两者串起来给测试与单文件场景用。

### 6.2 换源

```
选新文件 → 算新 MD5 → 冲突检查 → 落盘新文件 → 迁移引用 → 删旧文件 → 出报告
```

迁移顺序固定：库记录的 `md5/ext/size/duration_ms` → 手动歌单的 `entries` → 条件歌单的 `values` → 每个歌单的统计键 → 旧文件改名送回收站。任何一步失败都按内存备份回滚（`library.to_payload()` / `playlists.to_payload()`），并删掉刚写进去的新文件。

统计迁移失败只记日志：统计是附加物，不该拦住换源。

### 6.3 删除

库、歌单引用、统计、总播放次数四处一起摘；音频先改名成歌名再送回收站，这样在回收站里看到的是「歌名」而不是 MD5。数据改动与统计、总播放次数都纳入内存/文件快照回滚，任何一步失败都整体恢复；音频只在全部数据落盘成功后才送回收站。作者与标签组被引用时先阻止并列出引用方，`force` 才连引用一起删。

### 6.4 歌单解析

```
manual   → 按 entries 顺序，去重保序
filter   → 空集合起步，逐条求值：include 并集，exclude 差集
weighted → 逐条求值，把 condition.weight 累加到每首命中歌曲上得到权重字典；
           按权重生成允许重复的随机列表（<=0 不出现，小数部分按概率多出现一次）
default  → 完全沿用 source_uid 指向的另一张歌单（内容与类型一致）
           目标 all / music / playlist（递归，带访问栈） / tag / author
```

解析是纯函数：输入歌单与库，输出标识列表，不写文件。条件 / 权重歌单引用另一张歌单时递归解析，访问栈里重复出现就抛 `PlaylistCycleError`，界面只把那一行标红，不影响其它条件。默认歌单的自适应配置与统计仍记在默认歌单自己的 uid 下，不跟随来源歌单。权重歌单的自动跳过发生在随机列表生成之后，与权重计算相互独立。需要「歌单里可能有哪些歌」的地方（统计行、歌曲详情是否在歌单里）走 `possible_md5s()`，看全部权重为正的歌曲，不拿某一轮的随机结果当全集。

### 6.5 自适应

```
n = 记录条数，s = 其中跳过的条数
n <= min_plays → 概率 0
否则          → 概率 = min(base, 0.99) × s / n
```

`base` 在界面上是 1–99 的整数百分比，存进 JSON 仍是 0.01–0.99 的比例：公式直接乘比例，少一次换算；`0` 没有意义——关掉自适应就够了。

判定只在「自动前进」时发生：点歌单、点队列、选循环曲都不判定——用户明确点的歌被后台吞掉，会像按钮坏了。记录只在「下一首 / `Ctrl+C`」与自然播完时写一次，上一首、点队列、切歌单都不碰统计。每次「没跳过」的记录顺带把 `full_plays` 加一，这是歌单级的「完整播放次数」，只用于展示，不参与概率。

总播放次数是另一套账：全库一份，记在 `totals.json` 里，只受设置里 `common.record_total_plays` 一个开关控制——歌单的自适应关掉、调试状态打开，都照样记。判定标准看当时的环境：在歌单里播用那个歌单的 `skip_percent`，单曲循环用全局阈值，自然播完永远算一次。清空自适应（单曲、整张歌单、全部统计）都不动它。

### 6.6 player 的切歌

```
next / ended / failed
   → _advance(+1)
        → 从 index 往后扫：文件不在就记 missing 跳过；自适应命中就记 auto_skipped 跳过
        → 扫完一轮 → _next_round() 重建 order → 再扫
        → 两轮都扫不到 → Stop + notice（不再无限生成新轮）
```

`_advance` 是唯一决定「下一首是谁」的地方。`Load` / `Stop` 命令带单调递增的 `seq`，网页只认 `seq`，所以「拉一次状态」与「点一次下一首」走同一条路，重放安全。

### 6.7 番茄钟

```
开始 → pomodoro_start(uid, 本次覆盖)
        → Python 解析时长模式 / 背景 / 提示音 / 环境音 / 两个时段歌单
        → 返回 plan（含每段的 URL、两个音量、计时器比例、预备秒数与三个提示音参数）
      → 网页进入预备（plan.prep_seconds 秒，0 就是跳过，可手动跳过）
      → 预备结束：全屏 + 背景 + 环境音 + 第 1 段
        → pomodoro_phase(0) 决定这一段放不放、放哪张歌单、第一条命令
      → 每段结束：先上报时长，再 pomodoro_leave_phase 结算最后一首，最后 pomodoro_phase(i+1)
      → 最后一段结束：完成页，环境音继续，音乐按休息时段的设置
        → 追加一条播放记录
```

- **计时在网页里跑。** Python 不存「还剩多少秒」，只接收 `pomodoro_report(uid, focus_ms, rest_ms, completed)`：网页每 10 秒上报一次，暂停、切段、退出各补一次，`pagehide` 再补一次。这样休眠、断点、窗口最小化都不会让两边各算一套。
- **暂停不算时长。** 网页只在「没暂停」时累加 delta，Python 只做加法。
- **时段音乐走独立的 `PlayerSession`。** 普通播放器的队列、模式、进度都不受影响；退出番茄钟后原来的界面还在原处。
- **切回同一个时段接着放。** 离开一段时网页把当前曲目、播放位置与「这一首已经放了多少」报给 Python，按**歌单**记住；切回来时 `PlayerSession.restore(..., autoplay=True)` 落回原曲并跳到原位置，计时器从已放的时长继续。两个时段共用一张歌单、同一时段换过歌单再换回来都接得上。
- **段末的最后一首按「这张歌单还有没有下一段」结算。** 换段时网页先调 `pomodoro_leave_phase`：后面还有放同一张歌单的段就一首都不记，只把停在哪、已放多少留给下一段；是这张歌单的最后一段（或者整轮到此为止）就被结束截断，按歌单的 `skip_percent` 判一次——够阈值算一遍（记 `0`、完整播放 +1、总播放 +1），不够就什么都不记。「跳过本段」与倒计时走完走同一条路，中途退出按「最后一段」处理。
- **本段可以热改、也能跳过。** 面板「更多」打开的是「本次番茄钟设置」，可以改两个时段的歌单与顺序；`pomodoro_set_phases` 更新内存里的 plan 后立刻按当前段重算（换了歌单就换歌，没换就继续放）；「跳过本段」与倒计时走完是同一条路径（`advancePomodoroPhase`），已计时间照常上报。段位按**专注段**数：25/5/25/5/25/5/25 是 4 段，专注显示「第1/4段」，休息显示「已完成1/4段」。
- **「本次番茄钟设置」比退出确认低一层。** 它打开时按 `Alt+F4`，退出确认框要盖在它上面（`.pomo-more` 的 `z-index` 小于 `.pomo-confirm`）；点「继续计时」回去，设置框还在原处。
- **环境音用两个 `<audio>` 接力。** `<audio loop>` 在接缝处会空一拍（编码器延迟 + 元素重新起播），对雨声这类连续底噪特别明显；两个元素提前一个淡化时长交叉淡化，听感上没有断点。两段底噪互不相关，淡化用等功率曲线（淡入 `sin`、淡出 `1-cos`），线性曲线会在中点掉 3 dB，听起来就是「声音小了一下」。
- **提示音前压低音乐。** 结束前 `duck_ms` 毫秒音乐渐弱到 `duck_ratio`，提示音播完再按 `fade_in_ms` 渐强；这段时间禁止切歌（`holdTrack`）。三个值都是全局偏好：`duck_ms` 为 0 表示不压低，`fade_in_ms` 为 0 表示立刻恢复。
- **计时中鼠标 5 秒不动就隐藏。** 网页在 `pointermove / pointerdown / wheel / keydown` 上重置计时，到点给计时层加 `is-idle`（`cursor: none !important`），任何动作立刻恢复；确认框、完成页与「本次番茄钟设置」要点击，保持可见。
- **时长模式只支持奇数段。** 偶数下标是专注、奇数下标是休息，所以最后一段一定是专注段；管理器按「轮」编辑（每轮专注 + 休息，最后一轮只有专注），整轮增删而不是拖拽排序。
- **右下角歌曲名只在悬停时出现。** 番茄钟计时层右下角有一块半透明卡片，平时隐藏，鼠标移到右下角才浮出并带位移淡入动效；没有歌在放时整块不渲染。
- **三个提示框共用一套键盘与动画。** 退出确认、关窗确认与「本次番茄钟设置」都认 `Esc`（取消 / 继续计时）与 `Enter`（完成 / 退出）；下拉框与弹窗里的按钮自己吃这两个键，不抢。退出确认与关窗确认是同一个层，换文案时先播淡出、收完再换字淡入（`showPomodoroConfirm`），所以按 `Alt+F4` 不会原地跳字。
- **关窗先过番茄钟这一关。** `PlayerApi.on_closing()` 在计时没走完时返回 `False` 取消关闭（X 与 Alt+F4 都会走到 `FormClosing`），再从工作线程调 `evaluate_js("window.pomoAskClose()")` 让页面弹确认框——`closing` 在 UI 线程同步执行，直接调 `evaluate_js` 会死锁。确认后 `pomodoro_finish` 记下时长再 `force_close()`；完成页（`_pomo_done`）不再拦。页面不可用时直接放行，避免窗口关不掉。
- **每走完一轮记一条历史；中途退出但学够了也记一条。** 完整走完时网页把「开始时间 + 本轮专注 / 休息累计」交给 `pomodoro_record_session`；中途退出时 `pomodoro_finish` 带上同样的累计值，专注超过偏好里的 `record_minutes`（默认 20 分钟）才追加。记录里没有「完整」字段，只存时长；只走了一小段的不记。记录只存番茄钟的 uid，名称在展示时按 uid 现查，查不到就显示 uid。
- **资源导入是任务。** 图片转 PNG、视频转 H.264 MP4（去音轨）、音频取段 + B+A 中点交叉淡化、MP4 抽音轨转 MP3，全部在任务线程里跑，进度走 `poll_task`。
- **写盘与 `settings.json` 同一套。** 读改写全程持 `msvcrt` 文件锁，落盘走原子替换；manager 改配置与 player 记时长不会互相覆盖。

### 6.8 导出

```
选歌（详情「更多」或批量条） → 选目录 → 逐首 copyfile
  文件名 = 「歌名 - 作者1, 作者2.后缀」，非法字符丢弃，重名加 (2)
```

- **只复制，不转码。** 源文件是 `<数据目录>/music/{md5}.{ext}`，导出保留原始字节与后缀，库里的记录一个都不动。
- **文件名规则在 `core/naming.export_filename()`。** 不能出现在 Windows 文件名里的字符（`\ / : * ? " < > |` 与控制字符）直接丢掉而不是替换；首尾的点与空格去掉，长度截到 120，撞上 `CON` / `COM1` 这类保留设备名时前面补下划线。
- **同名不覆盖。** 目标目录里已有同名文件时依次试 `名字 (2).后缀`；缺文件的歌跳过并在结果里计数，界面提示「导出 N 首，M 首没成功」。

## 7. 前后端契约

每个改变状态的方法都返回完整快照，前端整体重绘；前端只保留视图状态（搜索词、多选集合、抽屉开合、概览页签）。

```json
{
    "ok": true,
    "message": "",
    "section": "songs",
    "selection": {
        "kind": "music",
        "uid": "a1b2…"
    },
    "language": "zh-CN",
    "languages": [
        {
            "code": "zh-CN",
            "name": "简体中文 (中国)"
        }
    ],
    "theme": "light",
    "library": {
        "authors": [],
        "tag_groups": [],
        "musics": []
    },
    "playlists": [],
    "settings": {},
    "keys": {
        "actions": {},
        "defaults": {}
    },
    "status": {},
    "counts": {},
    "overview": {},
    "warnings": [],
    "errors": []
}
```

| 类别     | 方法                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | 返回                                                          |
|----------|-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------|---------------------------------------------------------------|
| 读取     | `get_strings` / `get_state` / `get_playlist_songs` / `get_playlist_stats` / `get_music_stats`                                                                                                                                                                                                                                                                                                                                                                                                                                                 | 数据                                                          |
| 导航     | `select_section` / `select_item` / `clear_selection`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          | 快照                                                          |
| 歌曲     | `update_music_name` / `set_music_authors` / `toggle_music_tag` / `add_alias` / `remove_alias` / `move_alias`                                                                                                                                                                                                                                                                                                                                                                                                                                  | `{"ok"}` 或快照                                               |
| 批量     | `batch_add_tags` / `batch_add_to_playlist` / `delete_musics`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  | 快照                                                          |
| 歌单     | `create_playlist` / `update_playlist_name` / `set_playlist_entries` / `add_playlist_songs` / `remove_playlist_song` / `add_filter` / `update_filter` / `reorder_filters` / `remove_filter` / `delete_playlist` / `reorder_playlists`                                                                                                                                                                                                                                                                                                          | 快照                                                          |
| 自适应   | `update_adaptation` / `reset_stats`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           | 快照                                                          |
| 标签作者 | `create_tag_group` / `update_tag_group` / `add_tag` / `rename_tag` / `remove_tag` / `reorder_tags` / `reorder_tag_groups` / `delete_tag_group` / `create_author` / `update_author` / `delete_author` / `delete_empty_authors`                                                                                                                                                                                                                                                                                                                 | 快照                                                          |
| 设置     | `update_settings` / `set_shortcut` / `set_theme` / `set_language` / `clear_all_stats` / `refresh_status` / `browse_folder`                                                                                                                                                                                                                                                                                                                                                                                                                    | 快照 / 值                                                     |
| 系统     | `browse_import` / `browse_audio` / `open_data_dir` / `open_log_dir` / `run_integrity` / `start_integrity` / `fix_issues` / `launch_player` / `launch_simple`                                                                                                                                                                                                                                                                                                                                                                                  | 值或快照                                                      |
| 试听     | `audition_url`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | `{ok, url, title, duration_ms}`                               |
| 任务     | `start_import` / `start_replace_source` / `poll_task` / `cancel_task`                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | `{task_id}` / `{state, done, total, current, errors, result}` |
| 番茄钟   | manager：`create_pomodoro` / `update_pomodoro` / `rename_pomodoro` / `delete_pomodoro` / `reorder_pomodoros` / `create_duration_mode` / `update_duration_mode` / `delete_duration_mode` / `reorder_duration_modes` / `rename_duration_mode` / `update_pomodoro_asset` / `delete_background` / `delete_ring` / `delete_environment` / `reorder_backgrounds` / `reorder_rings` / `reorder_environments` / `browse_pomodoro_asset` / `probe_pomodoro_source` / `start_pomodoro_import` / `set_pomodoro_preferences` / `select_pomodoro_overview` | 快照或 `{task_id}`                                            |
|          | player：`select_pomodoro` / `clear_pomodoro` / `pomodoro_start` / `pomodoro_phase` / `pomodoro_leave_phase` / `pomodoro_set_phases` / `pomodoro_music_next` / `pomodoro_music_ended` / `pomodoro_music_failed` / `pomodoro_music_playing` / `pomodoro_report` / `pomodoro_record_session` / `pomodoro_finish` / `pomodoro_set_volumes` / `pomodoro_set_hud_scale` / `set_fullscreen`                                                                                                                                                          | `{ok, plan}` / `{ok, command}` / `{ok, recorded}` / 快照      |
| player   | `select_playlist` / `next_track` / `prev_track` / `jump_to` / `track_ended` / `track_failed` / `set_mode` / `pick_loop_song` / `set_playing` / `report_position` / `set_volume` / `set_queue_visible` / `list_songs` / `open_manager`                                                                                                                                                                                                                                                                                                         | 快照或 `{"ok"}`                                               |

规则：

- **越界或非法参数不抛异常**，原样返回当前快照。
- 逐字符触发的写入（名称、简介）返回 `{"ok": bool}`，前端做 420 ms 防抖；结构性操作前先 `flushNameSave()` / `flushPlaylistName()`。番茄钟的时长模式与三类资源共用 `update_pomodoro_asset(kind, uid, {name, description})`，理由相同：逐字符保存不该重绘整页。
- 防抖不是「丢了再补」：窗口失焦、页面隐藏与卸载前，前端把还在计时器里的名称与描述一起写下去（`flushPendingEdits()`）；输入框在窗口销毁时不一定收到 `blur`。
- 耗时操作（导入、深检、换源）必须走任务通道，`js_api` 里不阻塞。
- 带 `md5` 的播放事件一律校验「这个 md5 是不是当前曲」，不是就当作过期事件忽略，避免 `ended` 与随后的点击重复记账。
- 快捷键不走 `update_settings`：`set_shortcut` 先认写法、再看控制台读不读得到、再查同页有没有撞车，失败时返回 `{"ok": false, "reason": "invalid|unsupported|conflict"}`，成功时返回快照并附带 `shortcut` 说明改成了什么。管理器快照里的 `keys` 给出动作清单与出厂键，前端不再抄一份表。

## 8. 线程模型

| 线程          | 归属                            | 做什么                                | 禁止                                |
|---------------|---------------------------------|---------------------------------------|-------------------------------------|
| UI 线程       | pywebview                       | 窗口、`closing`、尺寸读写             | 阻塞、在 `closing` 里 `evaluate_js` |
| `js_api` 线程 | pywebview，每次调用一个         | 读写 JSON、算队列、组装快照（毫秒级） | 长任务、`sleep`、等网络             |
| 任务线程      | `threading.Thread(daemon=True)` | 导入、换源、深检                      | 直接调 `evaluate_js`、长时间持锁    |
| 媒体服务      | `ThreadingHTTPServer`           | Range 响应                            | 碰业务数据                          |
| 音频解码      | WebView2 渲染进程               | 解码与播放                            | 与 Python 共享状态                  |

规则：

- 库写入用「读-改-写 + 原子替换」，管理器内一把 `RLock`；统计写入用「一歌单一锁」（`filelock.exclusive`）。
- 任务线程只在提交阶段持锁；准备阶段（FFmpeg、MD5）在锁外。
- 深检在库的**副本**上跑（`Library.clone()`），拿到一致的时间点，也不会撞上导入线程正在加歌。
- 跨线程只传数据。任务线程只更新任务表，前端自己轮询。
- 网页是音频状态的唯一真相；Python 的 `playing` / `position_ms` 是镜像，只用于恢复与落盘。
- 番茄钟的计时同样以网页为准：Python 只累加网页报上来的时长，不自己数秒。
- 媒体服务的 `serve_forever` 用 50 ms 轮询（`POLL_INTERVAL`）：`shutdown()` 要等循环醒来，默认的 0.5 秒乘上同时开着的几个服务（音乐 + 番茄钟三个目录），关窗会白白卡两秒。它跑在自己的线程里，关窗时由 `closing` 同步停掉，不参与界面重绘。

## 9. 错误处理

| 场景                                         | 策略                                                                                                           |
|----------------------------------------------|----------------------------------------------------------------------------------------------------------------|
| `library.json` / `playlists.json` 结构损坏   | `ConfigError` → 记日志 → 弹窗给日志路径 → 退出，不静默重建                                                     |
| `settings.json` 缺字段、越界、分节被写成标量 | 读时夹取、整节回退默认值，记 warning，继续运行                                                                 |
| 单条记录字段非法                             | 跳过该条，记 warning，其余照常                                                                                 |
| 导入单个文件失败                             | 记入批次错误清单，继续处理下一个                                                                               |
| 播放失败 / 文件缺失                          | 跳过 + 队列标灰 + 一行提示，不中断整个队列                                                                     |
| 写盘失败                                     | Toast + 日志，界面保持原值，不假装成功                                                                         |
| 未捕获异常                                   | `sys.excepthook` 记录 → `logging_setup.flush()` → 原生 `MessageBoxW` → `os._exit(1)`；弹窗文案固定中文，不查语言包 |

原则：**能降级的降级，不能降级的必须留下可读的原因。任何静默失败都算缺陷。**

## 10. 配置与本地化

- 配置归属规则：**一个配置项只要被三个程序中两个或以上读取，就必须放进 `common`，界面上出现在「通用」页。** 只有单一程序使用的才允许放在自己的节里。快捷键按「谁响应它」分节（`manager.keys` / `simple.keys` / `player.keys`）：管理器只是替它们做编辑界面，运行时不读这些键，和 `player.order` 是同一个道理。
- `settings.update()` 与 `patch_player()` 都先读盘再合并，避免两个进程互相覆盖；写盘走「临时文件 + `os.replace`」。
- 日志三件套（`common.log_level` / `log_cleanup` / `log_retention_days`）在启动时先用默认值把文件开出来，读到设置后再调 `logging_setup.configure()` 重配：**文件名不变**，级别与清空立刻生效。设置页改这三项走同一条路，所以不需要重启。
- 语言包放 `app/locales/{语言代码}.json`，文件名即语言代码；启动时扫目录，放进去什么语言就支持什么语言。
- 查表顺序：当前语言 → 默认语言（`zh-CN`）→ 键名本身，绝不抛异常。
- 占位符统一 `{name}`；列举分隔符从语言包取（`list.separator`），不写死——中文是「、」，英文是 `, `。
- 管理器切语言立刻生效（文案、窗口标题、`<html lang>`、排序下拉框一起换）；player 与 simple 在启动时读一次。
- **只有用户在正常操作里会看到的文案进语言包**；异常路径（崩溃弹窗、日志、完整性报告）固定中文。崩溃时语言包本身可能读不出来，查表失败会让弹窗里只剩一个键名。
- 字段级说明见 [configuration.md](configuration.md)。

## 11. 测试

```
tests/
├─ conftest.py              固定语言、隔离音频目录、歌曲工厂、simple 的假依赖
├─ test_paths.py            路径解析
├─ test_settings.py         夹取、默认值、未知键保留、分节损坏
├─ test_keymap.py           快捷键写法、默认值、控制台字节
├─ test_models.py           归一化、校验、to_dict 只输出约定键
├─ test_library.py          实体读写与查询
├─ test_playlists.py        手动保序、条件集合、环检测、默认歌单落盘
├─ test_adaptation.py       环形缓冲、阈值、概率
├─ test_adaptation_record.py simple 的记录规则
├─ test_totals.py           歌曲级总播放次数与它的开关
├─ test_importer.py         MD5、重复、后缀白名单（假 ffmpeg）
├─ test_source.py           换源与删除的每个分支
├─ test_integrity.py        六类问题与三类修复
├─ test_queue.py            洗牌覆盖、接缝、列表循环、按名排序
├─ test_player_session.py   模式、轮次、队列、pin、跳过、缺失
├─ test_player_restore.py   启动恢复的六个分支
├─ test_player_api.py       快照结构、非法参数、不写库、令牌一致
├─ test_pomodoro.py         番茄钟模型、统计、资源引用、偏好
├─ test_pomodoro_sessions.py 播放记录的追加、上限与坏记录
├─ test_pomodoro_api.py     两个窗口的番茄钟接口与时段计划
├─ test_export.py           导出的文件名规则、复制与不覆盖
├─ test_api*.py             管理器的快照与编辑接口
├─ test_console_keys.py     绑定表到动作的映射
├─ test_simple_loop.py / test_simple_render.py   播放循环与方框对齐
├─ test_vlc.py              VLC 适配器
├─ test_i18n.py             文案完整性
├─ test_logging_setup.py    崩溃弹窗文案（固定中文，不查语言包）
└─ test_source_hygiene.py   静态守卫
```

约定：

- 涉及文件系统一律用 `tmp_path`；`conftest.py` 的 `isolated_media` 把音频目录指到临时目录，测试绝不碰真实音频。
- 系统能力注入假实现（假播放器、假时钟、假按键、假屏幕），测试里不起真实进程、不 sleep。
- 断言文案时用中文，`fixed_language` fixture 把语言钉在 `zh-CN`。
- 界面不做自动化，按 `reference.md` 3.13 的清单手工过一遍。番茄钟的界面改动另用本机 Edge 跑一遍冒烟（分组、详情、导入弹窗、预备、完成页、退出确认），脚本不进仓库。

```bash
uv run pytest
uv run ruff check .
uv run ruff format --check .
```

## 12. 不能破的约定

1. `core` 与 `system` 不导入界面库；界面库只在 `ui/` 里出现。
2. 入口文件不超过 30 行，只做「把 app 叫起来」。
3. 工作目录只在 `paths.py` 导入时钉到程序目录，别处不调用 `os.chdir`；内部路径一律来自 `paths.py`。
4. 写 JSON 一律原子替换，读 JSON 一律先夹取再使用。
5. 结构损坏要报错，不要静默重建——静默重建会把用户数据洗掉。
6. player 与 simple 不写库与歌单，只写统计与自己的界面状态。
7. 一个配置项被两个以上程序读取，就必须进 `common`（通用页）。
8. 队列永远是整张歌单；自适应命中只把那一首标成已播，不从队列里删。
9. 只有「下一首 / `Ctrl+C`」与自然播完写统计；上一首、点队列、切歌单不写。
10. `js_api` 方法不阻塞；耗时操作走任务通道。
11. 非法参数返回当前快照，不抛异常。
12. 两份 `styles.css` 的 `:root` 变量名集合必须相等。
13. 两份语言包的键集合与占位符集合必须相等。
14. 界面文案不写死：HTML 里是兜底，运行时由 `data-i18n*` 与 `T()` 覆盖。
15. 总播放次数只受 `common.record_total_plays` 控制：清空自适应（单曲 / 整张歌单 / 全部）不动它，歌单的自适应开关与调试状态也不影响它。
16. 快捷键只有一种写法（`app/keymap.py` 的规范形式），三端都从这里取默认值、都用它认字符串；界面上展示的 `Ctrl+←` 只是显示，存盘一律是 `Ctrl+ArrowLeft`。
17. 番茄钟的计时以网页为准，Python 只累加网页报上来的「未暂停时长」；不要在 Python 里自己数秒。
18. 番茄钟的时段音乐与普通播放器共用一套 `PlayerSession` 接口但互不干扰：退出番茄钟不能改变普通播放器的队列、模式与当前曲。
19. 番茄钟的「放不放」由引用决定：`focus.playlist` / `rest.playlist` / `environment` 为 `null` 就是不放，不再单独存开关。
20. 番茄钟的播放记录只追加：走完一轮写一条，中途退出但专注超过 `record_minutes` 也写一条；记录里只存番茄钟 uid，不存名称快照，也没有「完整」标记。
21. 临时提示只走底部那条状态栏（`.toast-root` 里的 `.toast`）：管理器与播放器用的是同一套颜色、尺寸与堆叠规则——最多三条、新的从下面进来、旧的往上挪一格、满了先让最老的一边飘走一边渐隐。播放器原来那条顶部琥珀色 `notice` 已经并入这里，别再单独造一种提示。
21. 番茄钟换段先结算最后一首：后面还有放同一张歌单的段就一首都不记（下一段接着放，计时器续上）；是最后一段才按歌单的 `skip_percent` 判一次，不够阈值什么都不记。
22. 有窗口的入口在创建任何窗口之前调用 `appid.claim(<入口>)`；设置晚了任务栏会并成一个按钮，而且一个进程只能设一次。

## 13. 偏离标准

| 标准条目       | 偏离                                                  | 原因                                                                                                                               |
|----------------|-------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| 3.1 选型       | 播放器也用 pywebview，不用 Qt                         | 与管理器共用同一套 HTML/CSS 与设计令牌，改样式刷新即可见；播放器没有需要原生窗口的场景，引入 Qt 等于多一套界面技术栈和 150 MB 依赖 |
| 3.2 窗口尺寸   | 播放器固定 960×620、最小 760×480，不按屏幕 85%        | 播放器是常驻小窗，铺满屏幕反而难用；尺寸记在 `player.json` 里                                                                      |
| 1.6 目录       | 多一个 `<数据目录>/player.json`                       | 窗口尺寸与队列开合是 player 私有的界面状态，不该进三端共享的 `settings.json`                                                       |
| 3.x 界面       | 轻量音乐播放器没有 `ui/`，界面由 `cli/` 承担          | 命令行没有 DOM，按「输入 / 渲染 / 编排」切分更合适；启动速度是这类工具的核心体验                                                   |
| 2.10 本地化    | 异常路径与内部日志固定中文，不进语言包                | 崩溃弹窗、日志、完整性报告只给本机用户看，且崩溃时语言包本身可能读不出来；查表失败会让弹窗里只剩一个键名                           |
| 3.10 键盘      | 不做硬件媒体键与全局热键                              | 只服务单机听歌，窗口内按键够用，也避免抢别的程序的键                                                                               |
| 3.10.2 快捷键  | 不设 `Ctrl+S`                                         | 全自动保存，每次改动都已落盘                                                                                                       |
| 3.3.4 关闭握手 | 关闭时不等网页回话，直接用内存里最多 2 秒旧的播放位置 | 在 `closing` 里等网页回话会死锁；用 2 秒的陈旧值换掉一次死锁风险                                                                   |
| 2.11 线程      | 音频状态由网页持有，Python 只持镜像                   | `<audio>` 是唯一真相；Python 轮询会引入延迟与两套状态                                                                              |
| 4.1 文档       | 使用手册出中英两份，维护者文档只出中文                | 与标准一致；`docs/old/` 里是重构前的实施计划，只作历史参考，不参与维护                                                             |
