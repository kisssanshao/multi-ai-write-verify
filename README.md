# 多个 AI 一起做事，谁来验最后一版？

写方拿薄纸折了一座纸桥，验方看过说明卡。假如临发出前，有人把“用薄纸试过”改成了“各种纸都能用”，**验方看过的，还是读者会收到的那一句吗？**

纸桥是个虚构例子。我们在试着让不同的 AI 助手分担写和验，也试着记清谁做了什么、谁对照什么检查过、结论能说到哪一步。这份记录还不能说明这样分工会更准。

## 谁负责什么

|角色|要回答的问题|要交出的东西|
|---|---|---|
|委托人|要解决什么，哪些事必须先问我？|目标、授权范围、需要自己决定的取舍|
|协调人|这一件交给谁，什么时候该停？|任务说明、写验分工、当前版本和未解决的问题|
|写方|怎样才算做完，我实际做到了哪一步？|完成条件草案、交付物、自测方法和遗漏|
|验方|不看作者的结论，我能独立得到什么结果？|补充的反例、检查记录和能复现的问题|
|挑错方|哪句话超出了原件能证明的范围？|有疑问的原句、依据和更准确的说法|

这张表只讲验一件任务时各自做什么。协调人安排谁先做、何时停，不能借此改变规则的意思、扩大授权或自行决定对外发布。挑错方要承担发出前的核对，须能查到原件，没参与这件事的制作、证据准备或结论起草，而且与写方使用不同的模型。

## 跟一件任务走一遍

下面以折纸桥为例，演示一件需要完整验收的任务该怎么走。

1. **派单。** 协调人把原图交给写方，指定另一方验收。任务只要求把原图写成说明卡，没要求推断其他纸张是否适用。
2. **先约定。** 写方提出每道折痕都要标方向。验方补一个例子：把其中一个箭头去掉，检查时应该指出缺在哪一步。双方写下同意的条件。
3. **交件和退回。** 写方交一版卡片并留下自查记录。验方先自己照图折，再看写方的记录。少了箭头就指出具体位置，改后再对新版复查。
4. **验收。** 协调人核对交来的版本和验方实际检查的版本。还有会让读者折错的地方就退回，不影响结果的小问题可留到下一版。反复退回时，按[检查规矩](rules.md)换办法或停下来。
5. **发出。** 如果要报告纸张的适用范围，请符合上述条件的人拿到原图和试折时的原始记录，核对真正要发的那句话，不能只看写方的笔记。只试过薄纸，就只写薄纸。

## 先试虚构示例

两支程序都只打印结果，不写日志。下面提到的示例输出全部来自虚构日志。

- 想自己试一次，看[工具用法](tools/README.md)。示例把说明卡和纸张说明分开记，前者停在退回，后者留有更正记录。纸张说明演示了另一种错：核过和发出的是同一版，两方却都没发现“各种纸都适用”缺少依据。

## 再看实际记录

纸桥练习到这里结束。下面记的是实际工作中的经历。

- 想看真实工作中出了什么差错，读[一天的记录](day-one.md)。例如，为什么只是想看一眼用法，就把正在使用的文件改了？
- 想知道哪些环节还缺证据，读[已知限度](limits.md)。我们还没核到一件从动笔前书面同意、到实际使用、再到汇报都按规矩走完的任务。

## English summary

Who checks the version readers actually receive? We are trying a review process for work shared among AI assistants. For software tasks that require full review, the author and reviewer agree in writing on acceptance criteria before work begins. The reviewer independently checks the original material before reading the author’s account. Before an important finding goes out, a reviewer must check the exact outgoing version against the original sources. That reviewer must use a different model from the author and have no part in doing the work, preparing the evidence or drafting the conclusion. The tools print results from a fictional log. We have yet to verify a task that followed the entire process through actual use and reporting.
