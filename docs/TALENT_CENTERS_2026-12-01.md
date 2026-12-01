# 人才服务中心招聘源接入记录

2026-12-01：新增人才服务中心来源层，补充现有31省人社厅采集。全国逐个市县的官网覆盖尚未完成，目录入口不等于已接入采集器。

## 为什么漏采

- 天津未配置人才服务中心招聘栏目；该列表的链接通过 onclick 给出，普通 href 解析会漏。已验证 POST newArticleAction!getzxList.do 的 cate_id=3013 分页接口。
- 用户给出的[天津招聘页面](https://www.tjrc.com.cn/app/beifang/ttsc.shtml)也保留大量2025年和更早的历史公告；不能把页面全部卡片数等同于近期仍可报名的公告数。本次读取其同一招聘公告分页栏目并按真实发布日期筛选。
- 河北原配置是通知公告 cid=1003，招聘公告在 cid=1004。两者独立，新增招聘栏目保留原通知栏目。
- 多个人才网站的 HTTP 200 是前端壳；必须验证公开接口、真实日期和原文链接，不能算作成功0条。

## 处理方式

- 最近30天；HTTP最多3站并发，不启动浏览器。API及有下一页的列表依次翻页；月日缺年时读取详情核实，不用抓取时间冒充发布日期。
- 目前接入招聘公告栏目，不等于每个网站的全部企业职位搜索库；最近30天是发布日期窗口，不保证这些公告现在仍在报名。
- 企业招聘进入秋招，机关/事业单位/学校等进入公考。原文标题保留，无法确定的截止日期/届别/人数留空。跨来源查重沿用已有模块，独有链接保留。
- 独立04:15北京时间采集，共用refresh锁；05:00现有refresh导出、同步内外表；07:00播报保持原时间。refresh有20小时新鲜度检查，失败可重试且保留该站近期旧快照。
- 飞书字段、标签和视图不变；现有容量守护及结构锁继续工作。失败按站记录，生产采集异常复用Bark/飞书告警，同一失败集合每天最多一次。
- 中间文件：server-talent-gongkao.json / server-talent-jobs.json / server-talent-status.json，位于SITE_DATA_DIR。

## 首轮实抓（不是飞书入表数）

环境：S1；时间：2026-12-01T17:29:42.616270+08:00。已适配17个招聘入口（16省级、1市级）；62条公考候选、122条秋招候选。目录46个入口涉及31省及15个地市入口，其中29个入口仍待适配。

“0”仅指所验证栏目本轮没有满足日期、招聘识别和噪音过滤规则的公告，不等于该省没有岗位；“—”为未接入适配器，不能当作采集成功0条。

|地区|来源|本轮近30天公告数|状态/缺口|
|---|---|---:|---|
|北京|[北京市人才服务中心](https://www.bjrc.com/)|—|ConnectError: |
|天津|[天津市人才服务中心](https://www.tjrc.com.cn/app/article/list/3013.shtml)|6|已验证|
|河北|[河北省人才服务中心（河北人才网）](https://www.hbrc.com.cn/web/class?cid=1004)|5|已验证|
|山西|[山西省人才市场](https://www.sjrc.com.cn/)|—|ConnectError: |
|内蒙古|[内蒙古人才网](https://www.nmrc.com.cn/Home/Index)|15|已验证|
|辽宁|[辽宁省人力资源市场](http://rlzy.lnrc.com.cn/)|—|HTTP 504|
|吉林|[吉林省人才市场](https://www.jlrc.com.cn/ww/index.html)|25|已验证|
|黑龙江|[黑龙江省人才服务中心（龙江人才网）](https://www.rc.com.cn/)|0|已验证|
|上海|[上海市人才服务中心](https://www.shrc.com.cn/website/notice/list)|1|已验证|
|江苏|[江苏省人才服务云平台](https://www.jssrcfwypt.org.cn/rcfwypt/?areaCode=320000)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|浙江|[浙江省人才市场](https://www.zjrc.com/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|安徽|[安徽公共招聘网](https://www.ahggzp.gov.cn/ww/b/a/wwba_graduates.html)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|福建|[中国海峡人才市场](https://ksbm.hxrc.com/inst_state.aspx)|5|已验证|
|江西|[江西省人力资源市场](https://www.jxrcfw.com/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|山东|[山东公共招聘网](https://www.sdggzp.cn/)|—|HTTP 502|
|河南|[河南省人才交流中心（中原人才网）](https://www.zyrc.com.cn/)|5|已验证|
|湖北|[湖北省人才市场](https://www.jobhb.com/)|12|已验证|
|湖南|[湖南省人才市场](https://www.hnrcsc.com/)|21|已验证|
|广东|[广东公共求职招聘服务平台](https://ggfw.hrss.gd.gov.cn/recruitment/internet/main/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|广西|[中国广西人才市场](https://sydw.gxrc.com/)|25|已验证|
|海南|[海南省公共招聘网](https://zhaopin.hainan.gov.cn/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|重庆|[重庆市人才市场](https://www.cqrc.net/)|9|已验证|
|四川|[四川省人才交流中心](https://www.scrc168.com/)|0|已验证|
|贵州|[贵州省人才大市场（贵州人才信息网）](https://www.gzrc.com.cn/channel/article/news/list?typeid=1&news_from=new_page)|2|已验证|
|云南|[云南人才市场](https://www.ynhr.com/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|西藏|[西藏人力资源市场管理服务中心](https://www.xzrcfw.com/)|—|ConnectError: |
|陕西|[陕西省人才交流服务中心](https://www.snhrm.com/ygqzp/index.jhtml)|39|已验证|
|甘肃|[甘肃省人力资源市场](https://www.gszhaopin.com/content/news/list/62/1.html)|1|已验证|
|青海|[青海公共就业招聘服务平台](https://qhrsggfw.org.cn/qhrst/index/qhrs/talant/index.jspx)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|宁夏|[宁夏公共招聘网](http://www.nxjob.cn/wcms/nxjob/byszp/)|—|RemoteProtocolError: Server disconnected without sending a response.|
|新疆|[新疆公共就业服务网](https://www.xjggjy.com/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|辽宁沈阳|[沈阳市人才市场](https://www.syrc.com.cn/index.php)|—|HTTP 503|
|浙江杭州|[杭州市就业服务平台](https://hzjy.hrss.hangzhou.gov.cn/)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|黑龙江大庆|[大庆市人才服务平台](https://dqjym.daqing.gov.cn/n2024/web/home)|—|HTTP 502|
|安徽滁州|[滁州市公共就业服务平台](https://chuz.ahggzp.gov.cn/ww/wwcaindex.html)|—|已核验入口；尚无经过日期和链接验证的列表适配器|
|河北邯郸|[邯郸市人才服务平台](https://hdrcfw.com/)|—|ConnectError: |
|安徽池州|[池州市公共就业服务平台](https://cz.ahggzp.gov.cn/ww/wwcaindex.html)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|安徽阜阳|[阜阳市公共就业服务平台](https://fy.ahggzp.gov.cn/ww/wwcaindex.html)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|江苏盐城|[盐城市人才服务云平台](https://www.jssrcfwypt.org.cn/rcfwypt/?areaCode=320900)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|江苏无锡|[无锡市人才服务云平台](https://www.jssrcfwypt.org.cn/rcfwypt/?areaCode=320200)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|安徽马鞍山|[马鞍山人才网](http://www.masrc.com.cn/info/showNewsDetail.asp?newsid=5923)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|山东威海|[威海市就业服务平台](https://www.rcrimg.com/zhaopin/#/home)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|广东佛山|[佛山人才网招聘频道](https://ggfw.hrss.foshan.gov.cn/ww/y/a/wwya_cont.html)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|四川宜宾|[宜宾人力资源市场网](http://www.ybrc128.com)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|北京顺义|[顺义区就业快车](http://www.lgjykc.com/zyzd/company-list.html)|—|官方目录列出的地市入口；尚待验证真实招聘列表和日期字段，不计入已接入数量|
|四川成都|[成都市人才服务中心（成都人才网）](https://www.rc114.com/)|13|已验证|

## 全国覆盖的实际边界

目录依据：[人社部省级公共就业和人才招聘网站名录](https://www.mohrss.gov.cn/wap/xw/rsxw/202103/W020210303262527063232.pdf)、[吉林大学就业中心31省及地市平台清单](https://jdjyw.jlu.edu.cn/portal/article/details?id=efdb8013c973453fb1df03ac1a2e6cb2)、[中国就业网公共服务机构目录](https://chinajob.mohrss.gov.cn/zbzl/zdhd/kzsxh/ggjyfwjg/)，并逐站核验真实页面。来源年月不同，旧链接已存在404、迁移、维护、DNS、前端壳等情况；待适配项不是已运行采集器。省级聚合栏目可含多个市县公告，但这不等于逐个市县人才中心官网均已接入。

## 飞书最终API回读

北京时间2026-12-01约18:28读回四张线上表；按规范化原文链接追踪公考，按公司+岗位及合并来源别名追踪秋招，同时读取系统created_time，区分本次部署期间新建行与已有行。以下是本批来源可对应的物理行，不能与其他来源的单轮同步日志直接相加，更不是“今天源站新发布岗位数”。

|表|全表实际行数|本批候选|候选可对应数|对应去重行数|本次部署期间新建行|原有行|
|---|---:|---:|---:|---:|---:|---:|
|内部公考|4797|62|62|62|55|7|
|公开公考|1604|62|60|60|55|5|
|内部秋招|18236|122|122|120|119|1|
|公开秋招|18236|122|122|120|119|1|

秋招122条候选最终对应120行，说明跨来源/同公司同岗位合并在生效。公考公开表过滤2条已截止公告：天津气象部门报名截止11-17；成都青羊区苏坡街道编外应急岗报名截止11-20。内部保留其历史资料。秋招容量守护input/output均18236、evicted_count=0、triggered=false，没有因为本次接入淘汰旧数据。首页HTTPS实测200。

天津逐条结果（每条公告可包含多个岗位，不将其招聘人数当作公告条数）：

|公告|源日期|内部|公开|本次是否新建|
|---|---|---|---|---|
|天津市事业单位2027年度第一批集中公开招聘工作人员|11-26|有|有|是|
|天津市第一中学（华苑校区）2027年公开招聘|11-24|有|有|是|
|天津市西青区教育系统2027年公开招聘|11-24|有|有|是|
|天津市地质矿产勘查开发局所属事业单位2027年公开招聘高层次人才|11-20|有|有|已有|
|天津市气象部门2027年度事业单位公开招聘应届毕业生（第1号）|11-06|有|已截止过滤|已有|
|天津海关所属事业单位2026年下半年面向社会公开招聘事业单位工作人员|11-03|有|有|是|

回读摘要JSON保留在S1 `/home/deploy/hot-gap-talent-verification-strict.json`，不包含凭据或完整邮箱内容。

## 验证

521 passed / 11 xfailed（1条既有Starlette/httpx弃用提示）；新增真实HTML/JSON fixture覆盖天津、河北、吉林、黑龙江、上海、福建、河南、湖北、湖南、广西、重庆、四川、陕西、甘肃、内蒙古、贵州、成都。覆盖跨源合并、失败保留、分页停止、挑战页拒收、无日期不猜年份及双出口。

## 修复过程中另行验证的问题

- 成都人才网转载的四川人事考试中心原文域名 `www.scpta.com.cn` 曾被旧信任规则拒收，现已加入精确官方域名名单；未取消其它来源的噪音和原文核验。官方迁址公告见[甘孜人事考试网](https://www.gzzrsks.com.cn/mobile/newsDetail/26878.html)。
- 发布平台所在省市不能当作岗位工作地点，已清空本批73条缺乏正文依据的地点回退值；不新增地点标签。只有标题明确写出“2027届”一类信息才填写届别，“2027年度”不能当作届别。
- 最后同步中飞书在HTTP 200响应内返回业务限流1254290，原客户端只识别HTTP 429。已补5秒、10秒有界退避，并尊重最多60秒的Retry-After；重试耗尽仍失败告警，不冒充同步成功。实测限流后重跑，内外公考/秋招均同步成功。
- 最终安装包SHA256：`9f1832b5f375d704ffd756cbab9f4b1eba1d562f9e91fb9a7b55b537fa4765d6`；S1保留各次安装/修复备份，最终限流修复备份为 `/opt/hot-gap-aggregator/.deploy-backups/20261201-182158-before-talent-feishu-backoff`。没有重启服务、改动私有邮箱、购买表任务、既有refresh/broadcast cron或容器。
