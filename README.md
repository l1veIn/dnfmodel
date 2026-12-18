# dnfmodel：用一张图做 DNF 角色外观

发一张图，就能把游戏里的职业换成你喜欢的角色。不用会画画，不用懂电脑。

## 怎么用

**1. 让 Codex 帮你装好**

打开 Codex，把下面这句话复制给它：

```
帮我安装 dnfmodel：在终端运行 npx -y dnfmodel。如果电脑上没有 Node.js，先帮我装好。
```

它问你能不能运行，就点同意。等它说装好了。

**2. 发图**

新开一个对话，发一张角色图，再说：

```
$dnfmodel 我想把女格斗家改成这个角色
```

“女格斗家”换成你想改的职业。

**3. 看，然后说**

它会给你一个网页链接。打开后，左边是游戏原来的样子，右边是新角色。

- 哪里不对，直接说，比如“跑步的时候左手不对”。
- 满意了，说“可以，做完全部动作”。

**4. 导出**

全部做完后，说“导出”。它会告诉你文件在哪，以及怎么放进游戏。

就这些。

---

**要知道的三件事**

- 装上以后，这个职业的所有角色都会变成新样子。删掉那个文件就变回原样。
- 它不会自己改你的游戏，也不会偷偷花钱。
- 只改外观，不改技能和数值。

许可：[MIT](LICENSE)。不附带任何游戏资源；补丁里的游戏素材和角色形象属于各自的权利人。

开发者：[架构说明](docs/dnfmodel/architecture.md) · [已知限制](docs/dnfmodel/limitations.md) · [验收指南](docs/dnfmodel/acceptance.md) · [测试报告](docs/dnfmodel/test_report.md) · [仓库版使用说明](docs/dnfmodel/仓库版使用说明.md) · 升级 `npx -y dnfmodel@latest` · 回退 `npx -y dnfmodel rollback` · 卸载 `npx -y dnfmodel uninstall`
