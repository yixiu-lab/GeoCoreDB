"""NBA 球星教学样本：人物身份为主题素材，成绩/效力/荣誉均是模拟数据。"""
def dataset():
    arenas=[('A01','洛杉矶球馆','Los Angeles',-118.267,34.043,19000),('A02','旧金山球馆','San Francisco',-122.388,37.768,18000),('A03','波士顿球馆','Boston',-71.062,42.366,19000),('A04','丹佛球馆','Denver',-105.008,39.749,19000),('A05','密尔沃基球馆','Milwaukee',-87.917,43.045,17000),('A06','达拉斯球馆','Dallas',-96.810,32.790,19000),('A07','菲尼克斯球馆','Phoenix',-112.071,33.445,18000),('A08','费城球馆','Philadelphia',-75.172,39.901,20000)]
    teams=[('T01','洛杉矶湖人','LAL','West','#f7b84b','A01'),('T02','金州勇士','GSW','West','#73a8ff','A02'),('T03','波士顿凯尔特人','BOS','East','#74d8a1','A03'),('T04','丹佛掘金','DEN','West','#80b7d6','A04'),('T05','密尔沃基雄鹿','MIL','East','#77bca9','A05'),('T06','达拉斯独行侠','DAL','West','#76baf3','A06'),('T07','菲尼克斯太阳','PHX','West','#b597ed','A07'),('T08','费城76人','PHI','East','#ef878d','A08')]
    stars=[('勒布朗·詹姆斯','LeBron James','SF',206,'USA',1),('斯蒂芬·库里','Stephen Curry','PG',188,'USA',2),('杰森·塔图姆','Jayson Tatum','SF',203,'USA',3),('尼古拉·约基奇','Nikola Jokic','C',211,'Serbia',4),('扬尼斯·阿德托昆博','Giannis Antetokounmpo','PF',211,'Greece',5),('卢卡·东契奇','Luka Doncic','PG',201,'Slovenia',6),('凯文·杜兰特','Kevin Durant','PF',211,'USA',7),('乔尔·恩比德','Joel Embiid','C',213,'Cameroon',8),('安东尼·戴维斯','Anthony Davis','PF',208,'USA',1),('克莱·汤普森','Klay Thompson','SG',198,'USA',2),('杰伦·布朗','Jaylen Brown','SG',198,'USA',3),('贾马尔·穆雷','Jamal Murray','PG',193,'Canada',4),('达米安·利拉德','Damian Lillard','PG',188,'USA',5),('凯里·欧文','Kyrie Irving','PG',188,'USA',6),('德文·布克','Devin Booker','SG',198,'USA',7),('泰雷斯·马克西','Tyrese Maxey','PG',188,'USA',8)]
    d={'players':[],'profiles':[],'arenas':[],'teams':[],'seasons':[],'stints':[],'stats':[],'awards':[],'honors':[]}
    for a in arenas: d['arenas'].append(dict(zip(('id','name','city','longitude','latitude','capacity'),a)))
    for t in teams: d['teams'].append(dict(zip(('id','name','abbr','conference','color','arena_id'),t)))
    for year in (2022,2023,2024): d['seasons'].append({'id':f'S{year}','name':f'{year}–{year+1} 教学赛季','start_year':year})
    for i,(name,english,pos,height,country,team) in enumerate(stars,1):
        pid=f'P{i:03}'
        d['players'].append(dict(id=pid,name=name,english=english,position=pos,height_cm=height,country=country))
        d['profiles'].append(dict(id=pid,birth_date='1990-01-01',draft_year=2010,bio='教学档案：生日、选秀、赛季成绩、效力关系和荣誉为模拟值，可在数据管理中维护。'))
        for year in (2022,2023,2024):
            sid=f'ST{year}{i:03}'
            d['stints'].append(dict(id=sid,player_id=pid,team_id=f'T{team:02}',season_id=f'S{year}',jersey=(i*3)%99))
            d['stats'].append(dict(id=f'X{year}{i:03}',stint_id=sid,games=55+(i*3)%25,points=round(19+(17-i)*0.65+(year-2022)*0.8,1),rebounds=round(3+(i*7)%85/10,1),assists=round(2+(i*11)%75/10,1)))
    d['awards']=[dict(id='AW01',name='赛季 MVP',description='模拟荣誉，用于多对多关联演示'),dict(id='AW02',name='全明星',description='模拟荣誉'),dict(id='AW03',name='最佳阵容',description='模拟荣誉')]
    for i in range(1,17): d['honors'].append(dict(id=f'H{i:03}',player_id=f'P{i:03}',award_id=f'AW{(i%3)+1:02}',season_id='S2024'))
    return d
