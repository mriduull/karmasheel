import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig,ax=plt.subplots(figsize=(8,4.3)); ax.set_xlim(-.6,3.6);ax.set_ylim(0,9);ax.axis('off')
actors=['Worker','React interface','Django API / service','PostgreSQL']
for i,t in enumerate(actors):
 ax.text(i,8.5,t,ha='center',va='center',fontsize=10,bbox=dict(boxstyle='round,pad=.45',fc='#f1f5f9',ec='#334155'));ax.plot([i,i],[.3,8.15],ls='--',lw=.8,color='#64748b')
def msg(y,a,b,t,ret=False):
 ax.annotate('',(b,y),(a,y),arrowprops=dict(arrowstyle='->',lw=1.05,color='#334155',linestyle='--' if ret else '-'));ax.text((a+b)/2,y+.13,t,ha='center',va='bottom',fontsize=8.5)
msg(7.4,0,1,'Request recommendations');msg(6.6,1,2,'Authenticated API request');msg(5.8,2,3,'Read profile and eligible jobs');msg(5.0,3,2,'Structured records',True);ax.text(2,4.25,'Filter, score, rank',ha='center',fontsize=9,bbox=dict(fc='white',ec='#64748b',boxstyle='round,pad=.3'));msg(3.5,2,1,'Ranked jobs + explanations',True);msg(2.7,1,0,'Display recommendation list',True);msg(1.9,0,1,'Select a job to apply');msg(1.1,1,2,'Application request');msg(.45,2,3,'Validate and save application');fig.savefig('Images/Recommendation_Sequence.pdf',bbox_inches='tight',pad_inches=.16);plt.close(fig)
