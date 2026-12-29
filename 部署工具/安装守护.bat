@echo off
chcp 65001 >nul
title 安装守护与开机自启
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0安装守护与自启.ps1"
