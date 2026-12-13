# 2026-12-13 分类书架与并行翻译

[PR 203](https://github.com/houxinli/genai-playground/pull/203) 在原有分页和进度之上提供作者、系列、标签目录。按原文修订缓存元数据，筛选后再分页。系列缺集数时保留发表顺序。

两路 Mac 接单共享服务端领取事务，避免同一作品同时写入。后台工具不需扫描用户文稿目录。原有登录、授权、版本检查和翻译溯源保持不变。

- [书架分类](../../apps/translation-studio/docs/specs/15-collections.md)
- [并发边界](../../apps/translation-studio/docs/specs/16-mac-parallel.md)
- [测试与线上验证](../../apps/translation-studio/docs/verification.md)
