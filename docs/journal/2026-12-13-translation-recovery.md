# 翻译恢复与任务导航

[PR 205](https://github.com/houxinli/genai-playground/pull/205) 为冻结原文逐段生成必填字段，消除由模型复写日文前缀带来的结构失败风险。第一版断点继续按原规则校验，混合来源版本保留不同段的提示词摘要。任务失败可按批次和原文段号定位。

任务列表与详情使用作品标题，并区分该任务的作品与之前阅读的文章。阅读、更新和系列排序各有正反两个方向。

- [恢复及排序契约](../../apps/translation-studio/docs/specs/18-translation-recovery.md)
- [验收记录](../../apps/translation-studio/docs/verification.md)
