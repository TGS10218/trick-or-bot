from glob import glob

from setuptools import find_packages, setup

package_name = 'tob_control'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/config', glob('config/*.yaml')),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='may',
    maintainer_email='maymayko9559@gmail.com',
    description='TODO: Package description',
    license='Apache-2.0',
    extras_require={
        'test': [
            'pytest',
        ],
    },
    entry_points={
        'console_scripts': [
            'boo_controller_node = tob_control.boo_controller_node:main',
            'pumpkin_controller = tob_control.pumpkin_controller_node:main',
            'return_home_node = tob_control.return_home_node:main',
            'nav2_watchdog = tob_control.nav2_watchdog:main',
            'peer_obstacle_node = tob_control.peer_obstacle_node:main',
        ],
    },
)
