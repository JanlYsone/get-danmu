import argparse
import logging
import os
from pathlib import Path
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from . import __version__
from .core import DanmuGetter,DanmuWebServer
from .config import ConfigManager
from .utils.danmu_updata import DanmuDataManager

# 初始化Rich控制台
console = Console()

def show_help(parser):
    """显示美化的帮助信息"""
    title = Text("get-danmu", style="bold magenta")
    title.append(f" v{__version__}", style="green")
    
    console.print(title)
    console.print("获取弹幕工具，支持多种参数配置\n", style="italic")
    
    # 参数表格
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("参数", style="bold")
    table.add_column("说明")
    
    # 位置参数
    table.add_row("url", "目标视频的URL链接（可选）")
    
    # 通用参数
    table.add_row("-h, --help", "显示帮助信息")
    table.add_row("-v, --version", "显示版本信息")
    table.add_row("--clear", "清理所有配置")
    
    # 网络参数
    table.add_row("--proxy", "设置代理服务器（例如 http://localhost:8080），不带参数则清理代理")
    table.add_row("--cookie", "读取cookie文件的路径")
    
    # 时间参数
    table.add_row("--start", "开始时间，格式为 分钟.秒 或 分钟:秒（例如 10:30 或 5.45）")
    table.add_row("--end", "结束时间，格式为 分钟.秒 或 分钟:秒")
    table.add_row("--resettime, -R", "重置时间参数（仅与--start同时可用）")
    
    # 输出参数
    table.add_row("--type", "设置输出数据类型，支持 csv 和 xml，默认是 csv")
    table.add_row("--savepath, -s", "设置保存位置，默认是当前目录")

    # 弹幕数据服务器参数
    table.add_row("--runserver [端口]", "启动Web弹幕服务（单独使用），默认端口80")
    table.add_row("--db 路径", "设置SQLite数据库文件路径（会保存到配置）")
    table.add_row("-S", "启用弹幕数据双保存：文件+SQLite数据库(CSV格式)")
    table.add_row("--data", "进入数据库管理")

    # 夸克监听相关
    table.add_row("--quark-cookie [cookie]", "设置夸克网盘 Cookie（不带参数则清除）")
    table.add_row("--quark-dir 路径", "设置要监听的夸克目录")
    table.add_row("--watch", "常驻监听模式：定时扫描并对新增视频生成弹幕 xml")
    table.add_row("--scan-once", "只扫描一次夸克目录并处理增量")
    table.add_row("--interval 秒", "监听间隔，默认 300")
    table.add_row("--min-age 秒", "文件修改距今多久才处理，默认 120（防止上传未完成）")
    table.add_row("--platforms", "限定平台，逗号分隔：tencent,iqiyi,youku,mgtv")
    table.add_row("--dry-run", "只匹配不下载不上传，用于验证匹配效果")
    
    console.print(table)
    
    # 示例
    console.print("\n[bold]示例:[/bold]")
    examples = [
        "get-danmu",  # 交互输入URL
        "get-danmu https://example.com/video",
        "get-danmu https://example.com/video --start 10:10 --end 30:20",
        "get-danmu https://example.com/video --type xml -s ./output",
        "get-danmu --proxy http://localhost:8080",
        "get-danmu --proxy  # 清理代理配置",
        "get-danmu --clear  # 清理所有配置"
    ]
    for example in examples:
        console.print(f"  {example}", style="green")

def parse_time(time_str):
    """
    将时间字符串（分钟.秒 或 分钟:秒）转换为总秒数
    返回: 总秒数（整数）或None
    """
    # 严格检查输入类型
    if not isinstance(time_str, str):
        raise TypeError(f"时间参数必须是字符串，实际得到: {type(time_str).__name__}")
    
    # 移除可能的空白字符
    time_str = time_str.strip()
    
    if not time_str:
        return None
        
    # 支持 . 或 : 作为分隔符
    if '.' in time_str:
        parts = time_str.split('.', 1)
    elif ':' in time_str:
        parts = time_str.split(':', 1)
    else:
        raise ValueError(f"无效的时间格式: {time_str}，请使用 分钟.秒 或 分钟:秒")
    
    # 验证部分数量
    if len(parts) < 1 or len(parts) > 2:
        raise ValueError(f"时间格式错误: {time_str}，请使用 分钟.秒 或 分钟:秒")
    
    try:
        # 解析分钟部分
        minutes = int(parts[0])
        if minutes < 0:
            raise ValueError("分钟不能为负数")
        
        # 解析秒部分（如果存在）
        seconds = int(parts[1]) if len(parts) > 1 and parts[1] else 0
        if seconds < 0 or seconds >= 60:
            raise ValueError("秒必须在0-59之间")
            
        return minutes * 60 + seconds
    except ValueError as e:
        raise ValueError(f"时间格式错误: {time_str}，{str(e)}")

def _setup_logging(log_dir):
    """配置日志：控制台 + 文件"""
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "watch.log")
    logger = logging.getLogger("get_danmu")
    if logger.handlers:
        return
    logger.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)
    file_handler = logging.FileHandler(log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)


def run_watch_mode(args, config_manager):
    """夸克网盘监听模式入口"""
    from .platforms import build_platforms
    from .pipeline import DanmuPipeline, watch_forever
    from .quark import QuarkClient, QuarkError, QuarkScanner, ScanStore

    cookie = config_manager.get_quark_cookie()
    if not cookie:
        console.print(Panel("请先配置夸克 Cookie：get-danmu --quark-cookie \"<浏览器复制的Cookie>\"", border_style="red"))
        return

    quark_dir = args.quark_dir or config_manager.get_quark_dir() or "/watching"
    # 安全边界：只允许操作 /watching 及其子目录，其余目录一律不动
    norm_dir = "/" + "/".join(p for p in quark_dir.replace("\\", "/").split("/") if p.strip())
    if norm_dir != "/watching" and not norm_dir.startswith("/watching/"):
        console.print(Panel("安全限制：只允许操作 /watching 及其子目录，收到: %s" % quark_dir, border_style="red"))
        return
    quark_dir = norm_dir

    platform_cookie = ""
    if args.cookie and os.path.exists(args.cookie):
        with open(args.cookie, "r", encoding="utf-8") as handle:
            platform_cookie = handle.read().strip()

    state_dir = config_manager.get_state_dir()
    _setup_logging(state_dir)

    proxy = config_manager.get_proxy()
    platform_names = None
    if args.platforms:
        platform_names = [name.strip() for name in args.platforms.split(",") if name.strip()]

    try:
        client = QuarkClient(cookie, proxy=proxy, watching_fid=config_manager.get_watching_fid())
        store = ScanStore(os.path.join(state_dir, "quark_scan.db"))
        scanner = QuarkScanner(
            client, store, root_path=quark_dir,
            min_age_seconds=args.min_age if args.min_age is not None else 120,
        )
        platforms = build_platforms(
            names=platform_names or config_manager.get_platforms(),
            proxy=proxy, cookie=platform_cookie,
        )
    except QuarkError as exc:
        console.print(Panel(f"夸克初始化失败: {exc}", border_style="red"))
        return

    pipeline = DanmuPipeline(
        scanner=scanner, client=client, store=store, platforms=platforms,
        cookie_path=args.cookie, dry_run=bool(args.dry_run),
    )

    console.print(Panel(
        "监听目录: %s\n平台: %s\n间隔: %s\n状态库: %s" % (
            quark_dir,
            ", ".join(platform.display for platform in platforms),
            "%d 秒" % (args.interval or config_manager.get_watch_interval()) if args.watch else "单次",
            os.path.join(state_dir, "quark_scan.db"),
        ),
        title="夸克弹幕流水线", border_style="blue",
    ))

    if args.watch:
        web_port = (os.environ.get("WEB_PORT") or "9000").strip()
        if web_port and web_port != "0":
            try:
                from .web import WatchWebServer
                web_port_number = int(web_port)
                web_server = WatchWebServer(
                    pipeline=pipeline, store=store, root_path=quark_dir,
                    host=(os.environ.get("WEB_HOST") or "0.0.0.0").strip() or "0.0.0.0",
                    port=web_port_number,
                )
                web_server.start()
                console.print(Panel(
                    "网页入口: http://<服务器IP>:%d\n电脑和手机浏览器打开同一地址，随时可手动拉取单个文件的弹幕" % web_port_number,
                    title="弹幕管理面板", border_style="cyan",
                ))
            except Exception as exc:
                logging.getLogger("get_danmu").warning("Web 管理入口启动失败: %s", exc)
                console.print(Panel("Web 管理入口启动失败: %s" % exc, border_style="yellow"))
        watch_forever(pipeline, interval=args.interval or config_manager.get_watch_interval())
    else:
        stats = pipeline.run_once()
        console.print(Panel(
            "新增 %(new)d，成功 %(done)d，跳过 %(skipped)d，失败 %(failed)d，刷新 %(refreshed)d" % stats,
            title="单次扫描完成", border_style="green",
        ))


def show_config_summary(args, proxy, url, db_path):
    """显示当前配置摘要"""
    table = Table(title="配置摘要", title_style="bold green")
    table.add_column("项目", style="cyan")
    table.add_column("值")
    
    table.add_row("URL", url or "未提供")
    table.add_row("代理", proxy or "未设置")
    table.add_row("输出类型", args.type)
    table.add_row("保存路径", args.savepath or "当前目录")
    table.add_row("Cookie文件", args.cookie or "未设置")
    # 新增数据库相关显示
    table.add_row("数据库路径", db_path or "未配置（使用--db设置）")
    table.add_row("数据库保存模式", "启用" if args.S else "禁用")
    
    # 处理时间参数，增加错误捕获
    start_seconds = None
    start_display = "未设置"
    if args.start:
        try:
            start_seconds = parse_time(args.start)
            start_display = f"{args.start} ({start_seconds}秒)"
        except (ValueError, TypeError) as e:
            start_display = f"[red]{args.start} (错误: {str(e)})[/red]"
    
    end_seconds = None
    end_display = "未设置"
    if args.end:
        try:
            end_seconds = parse_time(args.end)
            end_display = f"{args.end} ({end_seconds}秒)"
        except (ValueError, TypeError) as e:
            end_display = f"[red]{args.end} (错误: {str(e)})[/red]"
    
    table.add_row("开始时间", start_display)
    table.add_row("结束时间", end_display)
    table.add_row("重置时间", "是" if args.resettime else "否")
    
    console.print(table)
    
    # 如果时间解析有错误，返回False
    return start_seconds is not None or not args.start, end_seconds is not None or not args.end

def main():
    # 创建参数解析器
    parser = argparse.ArgumentParser(
        prog='get-danmu',
        description='获取弹幕工具',
        add_help=False  # 禁用默认帮助，使用自定义帮助
    )
    
    # 位置参数：URL链接
    parser.add_argument(
        'url', 
        nargs='?',  # 可选参数
        help='目标视频的URL链接'
    )
    
    # 可选参数
    parser.add_argument(
        '-v', '--version', 
        action='version', 
        version=f'%(prog)s {__version__}'
    )
    
    parser.add_argument(
        '--proxy', 
        nargs='?',  # 允许不带参数
        const='__clear__',  # 当--proxy不带参数时使用此值
        help='设置代理服务器，例如 http://localhost:8080，不带参数则清理代理'
    )
    
    parser.add_argument(
        '--start', 
        help='开始时间，格式为 分钟.秒 或 分钟:秒'
    )
    
    parser.add_argument(
        '--end', 
        help='结束时间，格式为 分钟.秒 或 分钟:秒'
    )
    
    parser.add_argument(
        '--resettime', '-R', 
        action='store_true', 
        help='重置时间参数（仅与--start同时可用）'
    )
    
    parser.add_argument(
        '--type', 
        default='csv', 
        help='设置输出数据类型，支持 csv 和 xml，默认是 csv'
    )
    
    parser.add_argument(
        '--savepath', '-s', 
        help='设置保存位置，默认是当前目录'
    )
    
    parser.add_argument(
        '--cookie', 
        help='读取cookie文件的路径'
    )
    
    parser.add_argument(
        '--clear', 
        action='store_true', 
        help='清理所有配置'
    )

    parser.add_argument(
        '--data', 
        action='store_true', 
        help='进入数据库管理'
    )
    
    parser.add_argument(
        '-h', '--help',
        action='store_true',
        help='显示帮助信息'
    )
    parser.add_argument(
        '--runserver',
        nargs='?',
        const=80,
        type=int,
        help='启动Web弹幕服务（单独使用），默认端口80'
    )
    parser.add_argument(
        '--db',
        nargs='?',  # 允许不带参数
        const='__clear__',  # 当--proxy不带参数时使用此值
        help='设置SQLite数据库文件路径，会保存到配置'
    )
    parser.add_argument(
        '-S',
        action='store_true',
        help='启用弹幕数据双保存：文件+SQLite数据库'
    )

    # 夸克网盘监听相关参数
    parser.add_argument(
        '--quark-cookie',
        nargs='?',
        const='__clear__',
        help='设置夸克网盘Cookie，不带参数则清除'
    )
    parser.add_argument(
        '--quark-dir',
        help='夸克网盘中要监听的目录（如 /我的影视/综艺/某综艺）'
    )
    parser.add_argument(
        '--watch',
        action='store_true',
        help='常驻监听模式：定时扫描夸克目录并自动生成弹幕'
    )
    parser.add_argument(
        '--scan-once',
        action='store_true',
        help='只扫描一次夸克目录并处理增量'
    )
    parser.add_argument(
        '--interval',
        type=int,
        help='监听间隔秒数，默认300'
    )
    parser.add_argument(
        '--min-age',
        type=int,
        help='文件最后修改距今多少秒才处理（防止上传未完成），默认120'
    )
    parser.add_argument(
        '--platforms',
        help='限定平台，逗号分隔：tencent,iqiyi,youku,mgtv'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='只匹配不下载不上传，用于验证匹配效果'
    )
    
    # 解析参数
    try:
        args = parser.parse_args()
    except Exception as e:
        console.print(Panel(
            f"参数解析错误: {str(e)}",
            border_style="red"
        ))
        return
    
    # 显示帮助信息
    if args.help:
        show_help(parser)
        return
    
    # 验证-R参数只能与--start同时使用
    if args.resettime and not args.start:
        console.print(Panel(
            "错误: -R/--resettime 只能与 --start 同时使用", 
            border_style="red"
        ))
        return
    
    
    
    # 验证输出类型只能是csv或xml
    if args.type.lower() not in ['csv', 'xml']:
        console.print(Panel(
            f"错误: 不支持的输出类型 '{args.type}'，仅支持 csv 和 xml", 
            border_style="red"
        ))
        return
    args.type = args.type.lower()  # 统一转为小写
    
    # 初始化配置管理器
    config_manager = ConfigManager()
    
    # 处理清理所有配置
    if args.clear:
        config_manager.clear_all_config()
        console.print(Panel(
            "所有配置已清理", 
            border_style="green"
        ))
        # 如果只是清理配置，不继续执行其他操作
        if not args.url and not args.proxy:
            return
    
    # 处理代理设置
    proxy = None
    if args.proxy is not None:
        # 处理代理清理
        if args.proxy == '__clear__' or args.proxy.strip() == '':
            config_manager.clear_proxy()
            console.print(Panel(
                "代理配置已清理", 
                border_style="green"
            ))
        else:
            # 设置新代理
            config_manager.save_proxy(args.proxy)
            console.print(Panel(
                f"代理已保存: {args.proxy}", 
                border_style="green"
            ))
            proxy = args.proxy
        if not args.url:
            return
    else:
        # 获取保存的代理
        proxy = config_manager.get_proxy()

    # 处理数据库路径配置
    if args.db:
        # 处理数据库清理
        if args.db == '__clear__' or args.db.strip() == '':
            config_manager.clear_db_path()
            console.print(Panel(
                "数据库配置已清理", 
                border_style="green"
            ))
        else:
            # 设置新数据库配置
            config_manager.save_db_path(args.db)
            console.print(Panel(f"SQLite数据库路径已保存: {args.db}", border_style="green"))
        return

    # 夸克网盘配置
    quark_touched = False
    if args.quark_cookie is not None:
        if args.quark_cookie == '__clear__' or not args.quark_cookie.strip():
            config_manager.clear_quark_cookie()
            console.print(Panel("夸克 Cookie 已清理", border_style="green"))
        else:
            config_manager.save_quark_cookie(args.quark_cookie)
            console.print(Panel("夸克 Cookie 已保存", border_style="green"))
        quark_touched = True
    if args.quark_dir:
        config_manager.save_quark_dir(args.quark_dir)
        console.print(Panel(f"夸克监听目录已保存: {args.quark_dir}", border_style="green"))
        quark_touched = True
    if args.interval:
        config_manager.save_watch_interval(args.interval)
        quark_touched = True
    if args.platforms:
        config_manager.save_platforms([n.strip() for n in args.platforms.split(',') if n.strip()])
        quark_touched = True

    if args.watch or args.scan_once:
        run_watch_mode(args, config_manager)
        return
    if quark_touched and not args.url:
        return

    # Web服务模式（单独使用，不执行弹幕获取）
    if args.runserver is not None:
        # 验证端口有效性
        port = args.runserver
        if not (0 < port <= 65535):
            console.print(Panel(f"无效端口号: {port}（需在1-65535之间）", border_style="red"))
            return
                
        # 启动Web服务
        console.print(Panel(f"正在启动Web弹幕服务，端口: {port}", border_style="blue"))
        # try:
        db_path = config_manager.get_db_path()
        if not db_path:
            console.print(Panel("请使用get-danmu --db path 指定数据库存放位置后再运行服务器", border_style="red"))
            return
        web_server = DanmuWebServer(port=port, db_path=db_path)
        web_server.run()  # 实际Flask逻辑由用户实现
        # except Exception as e:
        #     console.print(Panel(f"Web服务启动失败: {str(e)}", border_style="red"))
        return
    
    # 数据库管理
    if args.data:
        db_path = config_manager.get_db_path()
        try:
            if not os.path.exists(db_path):
                os.makedirs(db_path)
        except:
            console.print(f"[red]错误: 请使用get-danmu --db path 指定数据库存放位置后再运行方可保存至数据库[/red]")
            return 
        db_path=str(Path(db_path)).replace("\\", "/")
        # 拼接数据库文件完整路径
        custom_db_path = db_path+ '/danmu_data.db'
        # 获取保存的代理
        proxy = config_manager.get_proxy()


        manager = DanmuDataManager(db_path=custom_db_path,
                                   proxy=proxy,
                                   resettime=True if args.resettime else False,
                                   cookie_path=args.cookie)
        manager.run()
        return
    
    # 处理URL参数 - 支持交互输入
    url = args.url
    # 如果没有提供URL且不是只执行清理等操作，则交互获取URL
    if not url and not (args.proxy is not None or args.clear):
        console.print(Panel("请输入目标视频的URL链接（直接回车退出）", border_style="blue"))
        try:
            url = input("> ").strip()
            # 如果用户仍然输入空，则退出程序
            if not url:
                console.print(Panel("未输入URL，程序退出", border_style="yellow"))
                return
        except (KeyboardInterrupt, EOFError):
            console.print("\n" + Panel("程序已取消", border_style="yellow"))
            return
    
    # 如果提供了URL，创建DanmuGetter实例并处理
    if url:
        try:
            # 显示配置摘要并检查时间参数是否有效
            # 显示配置摘要
            db_path = config_manager.get_db_path()
            start_valid, end_valid = show_config_summary(args, proxy, url,db_path)
            
            # 如果时间参数无效，不继续执行
            if not (start_valid and end_valid):
                console.print(Panel(
                    "时间参数格式错误，请检查并重试",
                    border_style="red"
                ))
                return
            
            # 解析时间参数为秒（已在show_config_summary中验证过，这里直接解析）
            start_seconds = parse_time(args.start) if args.start else None
            end_seconds = parse_time(args.end) if args.end else None
            
            # 创建弹幕获取器实例
            danmu_getter = DanmuGetter(
                url=url,
                proxy=proxy,
                cookie_path=args.cookie,
                resettime=True if args.resettime else False,
                save_to_db=args.S,
                db_path=db_path
            )
            
            # 设置时间范围（秒）
            if start_seconds or end_seconds:
                danmu_getter.set_time_range(start_seconds, end_seconds)
            
            # 设置数据类型
            danmu_getter.set_data_type(args.type)
            
            # 设置保存路径
            if args.savepath:
                danmu_getter.set_save_path(args.savepath)
            
            # 执行获取弹幕
            console.print("\n[bold cyan]开始获取弹幕...[/bold cyan]")
            result = danmu_getter.run()
            
            # 显示成功信息
            console.print(Panel(
                f"成功获取 {result['count']} 条弹幕\n保存路径: {result['save_path']}",
                title="操作完成",
                border_style="green"
            ))
            
        except Exception as e:
            console.print(Panel(
                f"错误: {str(e)}",
                border_style="red"
            ))
            exit(1)

if __name__ == "__main__":
    main()
