"""扩充的篮球样本资料。表现、年份归属、荣誉和部分基础档案为可编辑模拟值。"""
from seed import dataset


def expanded_dataset():
    data=dataset()
    clubs=[
        ('芝加哥公牛','CHI','East','芝加哥球馆','Chicago',-87.674,41.881,'#c98279'),
        ('圣安东尼奥马刺','SAS','West','圣安东尼奥球馆','San Antonio',-98.437,29.427,'#a1aaa9'),
        ('迈阿密热火','MIA','East','迈阿密球馆','Miami',-80.188,25.781,'#c48277'),
        ('明尼苏达森林狼','MIN','West','明尼阿波利斯球馆','Minneapolis',-93.277,44.979,'#8cae9e'),
        ('俄克拉荷马城雷霆','OKC','West','俄克拉荷马城球馆','Oklahoma City',-97.515,35.463,'#81a5bd'),
        ('纽约尼克斯','NYK','East','纽约球馆','New York',-73.994,40.751,'#c89b70'),
        ('克利夫兰骑士','CLE','East','克利夫兰球馆','Cleveland',-81.688,41.496,'#ae8e79'),
        ('奥兰多魔术','ORL','East','奥兰多球馆','Orlando',-81.384,28.539,'#7ca6be'),
        ('休斯敦火箭','HOU','West','休斯敦球馆','Houston',-95.362,29.751,'#c78378'),
        ('亚特兰大老鹰','ATL','East','亚特兰大球馆','Atlanta',-84.396,33.757,'#b89172'),
        ('多伦多猛龙','TOR','East','多伦多球馆','Toronto',-79.379,43.643,'#bd8a83'),
        ('底特律活塞','DET','East','底特律球馆','Detroit',-83.055,42.341,'#8d9dba'),
    ]
    for i,(name,abbr,conference,arena,city,lon,lat,color) in enumerate(clubs,9):
        data['arenas'].append(dict(id=f'A{i:02}',name=arena,city=city,longitude=lon,latitude=lat,capacity=17500+(i*137)%3500))
        data['teams'].append(dict(id=f'T{i:02}',name=name,abbr=abbr,conference=conference,color=color,arena_id=f'A{i:02}'))
    more=[
        ('迈克尔·乔丹','Michael Jordan','SG',198,'USA',9,'以得分、攻防转换和外线防守为资料主题。'),
        ('科比·布莱恩特','Kobe Bryant','SG',198,'USA',1,'侧重中距离、脚步和外线进攻的球员档案。'),
        ('沙奎尔·奥尼尔','Shaquille O\'Neal','C',216,'USA',1,'以内线终结、篮板和禁区影响力为资料主题。'),
        ('蒂姆·邓肯','Tim Duncan','PF',211,'USA',10,'侧重内线基本功、防守与稳定性的档案。'),
        ('埃尔文·约翰逊','Magic Johnson','PG',206,'USA',1,'以组织、转换推进和高大控卫为主题的档案。'),
        ('拉里·伯德','Larry Bird','SF',206,'USA',3,'以投射、策应和锋线技术为主题的档案。'),
        ('哈基姆·奥拉朱旺','Hakeem Olajuwon','C',213,'Nigeria',17,'侧重低位脚步、护框与中锋技术的档案。'),
        ('德维恩·韦德','Dwyane Wade','SG',193,'USA',11,'以突破、终结和后卫防守为主题的档案。'),
        ('德克·诺维茨基','Dirk Nowitzki','PF',213,'Germany',6,'以空间型内线和中远距离投射为主题的档案。'),
        ('凯文·加内特','Kevin Garnett','PF',211,'USA',12,'以防守覆盖、篮板和策应为主题的档案。'),
        ('阿伦·艾弗森','Allen Iverson','PG',183,'USA',8,'以持球突破和后卫得分为主题的档案。'),
        ('文斯·卡特','Vince Carter','SG',198,'USA',19,'以锋卫运动能力和外线进攻为主题的档案。'),
        ('史蒂夫·纳什','Steve Nash','PG',191,'Canada',7,'侧重组织传球与后卫投射的档案。'),
        ('斯科蒂·皮蓬','Scottie Pippen','SF',203,'USA',9,'以全能锋线、防守和转换进攻为主题的档案。'),
        ('科怀·伦纳德','Kawhi Leonard','SF',201,'USA',10,'侧重锋线防守与持球进攻的档案。'),
        ('保罗·乔治','Paul George','SF',203,'USA',14,'侧重外线投射和锋线攻防的档案。'),
        ('吉米·巴特勒','Jimmy Butler','SF',201,'USA',11,'以锋线持球、对抗与防守为主题的档案。'),
        ('詹姆斯·哈登','James Harden','SG',196,'USA',17,'以持球创造、组织与后卫得分为主题的档案。'),
        ('特雷西·麦克格雷迪','Tracy McGrady','SG',203,'USA',16,'以锋卫持球进攻和得分技巧为主题的档案。'),
        ('拉塞尔·威斯布鲁克','Russell Westbrook','PG',191,'USA',13,'以转换冲击、组织和后卫篮板为主题的档案。'),
        ('谢伊·吉尔杰斯-亚历山大','Shai Gilgeous-Alexander','PG',198,'Canada',13,'以节奏变化、突破和后卫得分为主题的档案。'),
        ('安东尼·爱德华兹','Anthony Edwards','SG',193,'USA',12,'以外线冲击与运动能力为主题的档案。'),
        ('维克托·文班亚马','Victor Wembanyama','C',224,'France',10,'以高大内线的护框与空间能力为主题的档案。'),
        ('多诺万·米切尔','Donovan Mitchell','SG',191,'USA',15,'以持球突破和后卫得分为主题的档案。'),
    ]
    team_map={f'P{i:03}':team for i,team in enumerate([1,2,3,4,5,6,7,8,1,2,3,4,5,6,7,8],1)}
    for i,(name,english,position,height,country,team,bio) in enumerate(more,17):
        pid=f'P{i:03}';team_map[pid]=team
        data['players'].append(dict(id=pid,name=name,english=english,position=position,height_cm=height,country=country))
        data['profiles'].append(dict(id=pid,birth_date=f'{1980+i%22}-01-01',draft_year=1995+i%27,bio=bio+' 赛季归属、日期、荣誉和表现为编辑样本，可按需要修改。'))
    for year in (2020,2021):data['seasons'].append(dict(id=f'S{year}',name=f'{year}–{year+1} 赛季',start_year=year))
    data['seasons'].sort(key=lambda r:r['start_year'])
    existing={r['id'] for r in data['stints']}
    for player in data['players']:
        i=int(player['id'][1:])
        for year in range(2020,2025):
            sid=f'ST{year}{i:03}'
            if sid in existing:continue
            data['stints'].append(dict(id=sid,player_id=player['id'],team_id=f'T{team_map[player["id"]]:02}',season_id=f'S{year}',jersey=(i*3)%99))
            data['stats'].append(dict(id=f'X{year}{i:03}',stint_id=sid,games=50+(i*7+year)%33,points=round(15+(i*13+year*3)%180/10,1),rebounds=round(2+(i*7+year)%110/10,1),assists=round(1+(i*11+year)%95/10,1)))
    for n,name in enumerate(['最佳防守阵容','进步球员','最佳新秀'],4):data['awards'].append(dict(id=f'AW{n:02}',name=name,description='可编辑的荣誉分类；获奖关联为样本记录。'))
    for player in data['players']:
        i=int(player['id'][1:])
        for year in (2021,2023):data['honors'].append(dict(id=f'HX{year}{i:03}',player_id=player['id'],award_id=f'AW{1+i%6:02}',season_id=f'S{year}'))
    return data
