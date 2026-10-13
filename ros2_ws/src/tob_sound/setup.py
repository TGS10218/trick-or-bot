from setuptools import find_packages, setup

package_name = 'tob_sound'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='mingja',
    maintainer_email='codesorryy@gmail.com',
    description='게임 사건에 맞춰 두 로봇(Create 3) 스피커로 삐 소리를 낸다',
    license='Apache-2.0',
    entry_points={
        'console_scripts': [
            'robot_sound_node = tob_sound.robot_sound_node:main',
        ],
    },
)
