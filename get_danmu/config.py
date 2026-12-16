import json
import os
from pathlib import Path

class ConfigManager:
    def __init__(self):
        # 配置文件路径（可用 GET_DANMU_HOME 覆盖，便于 Docker/便携部署）
        self.config_dir = Path(os.environ.get("GET_DANMU_HOME") or (Path.home() / ".get_danmu"))
        self.config_file = self.config_dir / "config.json"
        
        # 确保配置目录存在
        self.config_dir.mkdir(exist_ok=True)
        
        # 初始化配置文件
        if not self.config_file.exists():
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump({}, f, ensure_ascii=False, indent=2)
    
    def load_config(self):
        """加载配置文件"""
        with open(self.config_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def save_config(self, config):
        """保存配置到文件"""
        with open(self.config_file, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    
    def save_proxy(self, proxy):
        """保存代理配置"""
        config = self.load_config()
        config['proxy'] = proxy
        self.save_config(config)
    
    def get_proxy(self):
        """获取保存的代理配置"""
        config = self.load_config()
        return config.get('proxy')
    
    def clear_proxy(self):
        """清理代理配置"""
        config = self.load_config()
        if 'proxy' in config:
            del config['proxy']
            self.save_config(config)

    # 新增：数据库路径配置
    def save_db_path(self, db_path):
        if not isinstance(db_path, str) or not db_path.strip():
            raise ValueError("数据库路径必须是有效的字符串")
        abs_db_path = str(Path(db_path.strip()).absolute())
        config = self.load_config()
        config['db_path'] = abs_db_path
        self.save_config(config)

    def get_db_path(self):
        return self.load_config().get('db_path')

    def clear_db_path(self):
        """清理db配置"""
        config = self.load_config()
        if 'db_path' in config:
            del config['db_path']
            self.save_config(config)

    def clear_all_config(self):
        """清理所有配置"""
        if self.config_file.exists():
            os.remove(self.config_file)
        # 重新创建空配置文件
        self.__init__()

    # 新增：夸克网盘与监听相关配置
    def save_quark_cookie(self, cookie):
        if not isinstance(cookie, str) or not cookie.strip():
            raise ValueError("夸克 Cookie 必须是有效的字符串")
        config = self.load_config()
        config['quark_cookie'] = cookie.strip()
        self.save_config(config)

    def get_quark_cookie(self):
        return os.environ.get("QUARK_COOKIE") or self.load_config().get('quark_cookie')

    def clear_quark_cookie(self):
        config = self.load_config()
        if 'quark_cookie' in config:
            del config['quark_cookie']
            self.save_config(config)

    def save_quark_dir(self, quark_dir):
        if not isinstance(quark_dir, str) or not quark_dir.strip():
            raise ValueError("夸克目录必须是有效的字符串")
        config = self.load_config()
        config['quark_dir'] = quark_dir.strip()
        self.save_config(config)

    def get_quark_dir(self):
        return os.environ.get("QUARK_DIR") or self.load_config().get('quark_dir')

    def get_watching_fid(self):
        """watching 目录的 fid，配置后可完全跳过读取根目录列表"""
        return os.environ.get("QUARK_WATCHING_FID") or self.load_config().get('watching_fid')

    def save_watch_interval(self, interval):
        config = self.load_config()
        config['watch_interval'] = int(interval)
        self.save_config(config)

    def get_watch_interval(self, default=300):
        env_value = os.environ.get("WATCH_INTERVAL")
        if env_value and env_value.isdigit():
            return int(env_value)
        return int(self.load_config().get('watch_interval') or default)

    def save_platforms(self, platforms):
        config = self.load_config()
        config['platforms'] = list(platforms)
        self.save_config(config)

    def get_platforms(self):
        env_value = os.environ.get("PLATFORMS")
        if env_value:
            return [name.strip() for name in env_value.split(",") if name.strip()]
        return self.load_config().get('platforms')

    def get_state_dir(self):
        """本地状态/日志目录"""
        path = self.config_dir / "state"
        path.mkdir(parents=True, exist_ok=True)
        return str(path)

