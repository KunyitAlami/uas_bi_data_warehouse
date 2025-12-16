import subprocess
import os
import logging
from datetime import datetime
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

BASE_DIR = Path('/app')

EXPORTS = [
    {
        'container': 'mysql_dwh',
        'database': 'dwh_project',
        'output_dir': BASE_DIR / 'database' / 'warehouse',
        'output_file': 'dwh_project.sql'
    },
    {
        'container': 'mysql_dwh_mart',
        'database': 'dwh_project_mart',
        'output_dir': BASE_DIR / 'database' / 'datamart',
        'output_file': 'dwh_project_mart.sql'
    },
    {
        'container': 'mysql_dwh_olap',
        'database': 'dwh_project_olap',
        'output_dir': BASE_DIR / 'database' / 'olap',
        'output_file': 'dwh_project_olap.sql'
    }
]

def export_mysql_to_sql(container_name, db_name, output_path):
    """
    Export MySQL database to .sql file using mysqldump
    """
    try:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"Exporting {db_name} from {container_name}...")
        logger.info(f"Output path: {output_path}")

        cmd = [
            'docker', 'exec', container_name,
            'mysqldump',
            '-u', 'root',
            '-proot',  
            '--single-transaction', 
            '--skip-lock-tables', 
            '--add-drop-table', 
            '--databases', db_name
        ]

        with open(output_path, 'w', encoding='utf-8') as f:
            result = subprocess.run(
                cmd,
                stdout=f,
                stderr=subprocess.PIPE,
                check=True,
                text=True
            )

        file_size = output_path.stat().st_size
        size_mb = file_size / (1024 * 1024)
        
        logger.info(f"✓ Exported {db_name} to {output_path} ({size_mb:.2f} MB)")
        return True
        
    except subprocess.CalledProcessError as e:
        logger.error(f"✗ Failed to export {db_name}: {e.stderr}")
        return False
    except Exception as e:
        logger.error(f"✗ Error exporting {db_name}: {e}")
        return False


def export_with_timestamp(container_name, db_name, output_dir, base_filename):
    """
    Export dengan timestamp untuk versioning
    """
    output_dir = Path(output_dir)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    filename_with_timestamp = f"{base_filename.replace('.sql', '')}_{timestamp}.sql"
    
    output_path = output_dir / filename_with_timestamp
    
    if export_mysql_to_sql(container_name, db_name, output_path):
        latest_path = output_dir / base_filename
        
        try:
            import shutil
            shutil.copy2(output_path, latest_path)
            logger.info(f"✓ Created latest version: {latest_path}")
        except Exception as e:
            logger.warning(f"Could not create latest version: {e}")
        
        return True
    return False


def main():
    logger.info("=" * 60)
    logger.info("EXPORTING MySQL DATABASES TO .SQL FILES")
    logger.info("=" * 60)
    
    success_count = 0
    total_count = len(EXPORTS)
    
    for export_config in EXPORTS:
        container = export_config['container']
        database = export_config['database']
        output_dir = export_config['output_dir']
        output_file = export_config['output_file']
        
        if export_with_timestamp(container, database, output_dir, output_file):
            success_count += 1
    
    logger.info("=" * 60)
    logger.info(f"EXPORT COMPLETE: {success_count}/{total_count} successful")
    logger.info("=" * 60)

    logger.info("\nExported files:")
    for export_config in EXPORTS:
        output_path = Path(export_config['output_dir']) / export_config['output_file']
        if output_path.exists():
            size_mb = output_path.stat().st_size / (1024 * 1024)
            logger.info(f"  ✓ {output_path} ({size_mb:.2f} MB)")
        else:
            logger.info(f"  ✗ {output_path} (NOT FOUND)")


if __name__ == "__main__":
    main()