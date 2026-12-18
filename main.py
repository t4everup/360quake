"""
Main entry point for the application.
"""
import sys
import os
import traceback
import json  # 添加json导入

def _resource_path(relative: str) -> str:
    """获取打包后资源文件路径（源码运行时相对于项目根目录）"""
    base = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative)

def main():
    """Main entry point"""
    try:
        # Windows 任务栏使用独立的 AppUserModelID，确保正确显示应用图标
        if sys.platform == 'win32':
            try:
                import ctypes
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    'RiderTimeDecade.360Quake.QueryTool'
                )
            except Exception:
                pass

        # 调试环境变量默认关闭，避免 Qt 插件加载与日志输出拖慢启动/查询
        os.environ.setdefault('QT_DEBUG_PLUGINS', '0')

        # 设置工作目录为程序所在目录
        if getattr(sys, 'frozen', False):
            # 如果是打包后的可执行文件
            application_path = os.path.dirname(sys.executable)
            # 添加 Qt 库路径到系统路径
            qt_bin_path = os.path.join(application_path, 'PySide6', 'Qt6', 'bin')
            qt_plugins_path = os.path.join(application_path, 'PySide6', 'Qt6', 'plugins')
            if os.path.exists(qt_bin_path):
                os.environ['PATH'] = qt_bin_path + os.pathsep + os.environ.get('PATH', '')
                print(f"Added Qt bin path: {qt_bin_path}")
            if os.path.exists(qt_plugins_path):
                os.environ['QT_PLUGIN_PATH'] = qt_plugins_path
                print(f"Added Qt plugin path: {qt_plugins_path}")
        else:
            # 如果是直接运行 Python 脚本
            application_path = os.path.dirname(os.path.abspath(__file__))
            # 添加 Qt 库路径到系统路径
            import site
            site_packages = site.getsitepackages()[0]
            qt_bin_path = os.path.join(site_packages, 'PySide6', 'Qt6', 'bin')
            qt_plugins_path = os.path.join(site_packages, 'PySide6', 'Qt6', 'plugins')
            if os.path.exists(qt_bin_path):
                os.environ['PATH'] = qt_bin_path + os.pathsep + os.environ.get('PATH', '')
                print(f"Added Qt bin path: {qt_bin_path}")
            if os.path.exists(qt_plugins_path):
                os.environ['QT_PLUGIN_PATH'] = qt_plugins_path
                print(f"Added Qt plugin path: {qt_plugins_path}")
        
        os.chdir(application_path)
        print(f"Working directory: {application_path}")
        
        # 导入 Qt 模块
        print("Importing PySide6...")
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QCoreApplication
        print("PySide6 imported successfully")
        
        # 设置应用程序属性
        QCoreApplication.setOrganizationName("360")
        QCoreApplication.setApplicationName("360 Quake Query Tool")
        
        # 创建应用实例
        print("Creating application instance...")
        app = QApplication(sys.argv)

        # 尽早设置应用级窗口/任务栏图标（素材已打包进 assets/icon.ico）
        try:
            from PySide6.QtGui import QIcon
            for rel in ('assets/icon.ico', 'assets/icon.png'):
                icon_path = _resource_path(rel)
                if os.path.exists(icon_path):
                    app_icon = QIcon(icon_path)
                    if not app_icon.isNull():
                        app.setWindowIcon(app_icon)
                        break
        except Exception:
            pass
        
        # 导入主窗口
        print("Importing MainWindow...")
        from src.ui.main_window import MainWindow
        
        # 创建主窗口
        print("Creating main window...")
        window = MainWindow()
        window.show()
        
        # 运行应用
        print("Starting application...")
        sys.exit(app.exec())
        
    except Exception as e:
        print(f"Error: {str(e)}")
        print("Traceback:")
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main() 