"""Descriptive analysis of the hourly city grids."""
import pandas as pd
import numpy as np
from . import thesis_pm25 as p
from matplotlib import pyplot as plt


def save(name):
    plt.tight_layout()
    plt.savefig(p.OUT / (name+".png"), dpi=145)
    plt.close()


def run():
    df = pd.read_csv(p.OUT/"processed_pm25.csv",parse_dates=["timestamp"],low_memory=False)
    local = df.timestamp.dt.tz_convert(p.ZONE)
    df = df.assign(year=local.dt.year, month=local.dt.month, hour=local.dt.hour,
                   weekday=local.dt.dayofweek, season=(local.dt.month%12)//3)
    groups = df.groupby("city")
    summary = groups.pm25.describe(percentiles=[.25,.5,.75,.95,.99])
    limit = summary["75%"]+1.5*(summary["75%"]-summary["25%"])
    summary["upper_fence"] = limit
    summary["above_fence"] = df.pm25.gt(df.city.map(limit)).groupby(df.city).sum()
    summary.to_csv(p.OUT/"summary.csv")
    for field in ["year","month","season","hour","weekday"]:
        table = df.groupby(["city",field]).pm25.agg(["size","count","mean","median","std"])
        table.to_csv(p.OUT/(field+".csv"))
    matched = df.pivot(index="timestamp",columns="city",values="pm25").dropna()
    matched.describe().to_csv(p.OUT/"matched.csv")
    print(summary.to_string(),matched.mean(),len(matched))
    colors = ["#147c79","#d46632"]
    fig, axes = plt.subplots(1,2,figsize=(10,4))
    for (city,d),color in zip(groups,colors):
        axes[0].hist(d.pm25.dropna(),bins=np.arange(0,356,5),density=True,
                     histtype="step",color=color,label=city,linewidth=1.7)
    axes[0].legend()
    axes[0].set(xlabel="PM2.5 (µg/m³)",ylabel="Density",yscale="log")
    axes[1].boxplot([d.pm25.dropna() for _,d in groups],tick_labels=sorted(df.city.unique()),
                    flierprops={"markersize":1.5})
    axes[1].set_ylabel("PM2.5 (µg/m³)")
    save("distribution")
    fig,axes=plt.subplots(2,2,figsize=(11,7))
    for ax,k in zip(axes.flat,["year","month","hour","weekday"]):
        df.groupby([k,"city"]).pm25.mean().unstack().plot(ax=ax,color=colors)
        ax.set_ylabel("Mean PM2.5 (µg/m³)")
    save("cycles")
    fig,axes=plt.subplots(2,2,figsize=(12,7))
    for row,(city,d) in enumerate(groups):
        for ax,values,title,cap in zip(axes[row],[d.pm25,100*d.pm25.isna()],
                                      ["PM2.5 (µg/m³)","Missing (%)"],[80,100]):
            table = values.groupby([d.year,d.month]).mean().unstack()
            im=ax.imshow(table,aspect="auto",cmap="viridis",vmin=0,vmax=cap)
            ax.set(yticks=range(len(table)),yticklabels=table.index,xticks=range(12),
                   xticklabels=range(1,13), title=city+" · "+title)
            fig.colorbar(im,ax=ax)
    save("monthly")
    fig,axes=plt.subplots(2,2,figsize=(13,9))
    for row,(city,d) in enumerate(groups):
        z=d[["pm25","pm10","avg_no2","avg_temperature","avg_pressure","avg_humidity",
             "avg_wind_speed","total_rain"]].dropna(axis=1,how="all")
        corr=z.corr()
        corr.to_csv(p.OUT/(city+"_correlation.csv"))
        print(city,corr.pm25.to_dict())
        ax=axes[row,0]
        ax.hexbin(d.avg_temperature,d.pm25,gridsize=50,bins="log",mincnt=1)
        ax.set(title=city,xlabel="Temperature (°C)",ylabel="PM2.5 (µg/m³)")
        ax=axes[row,1]
        im=ax.imshow(corr,vmin=-1,vmax=1,cmap="RdBu_r")
        ticks=range(len(corr))
        ax.set(xticks=ticks,yticks=ticks,yticklabels=corr.index)
        ax.set_xticklabels(corr.index,rotation=40,ha="right")
        fig.colorbar(im,ax=ax)
    save("correlation")
    plt.figure(figsize=(6,5))
    plt.scatter(matched.yerevan,matched.gyumri,s=2,alpha=.15,color=colors[0])
    plt.xlabel("Yerevan PM2.5 (µg/m³)")
    plt.ylabel("Gyumri PM2.5 (µg/m³)")
    save("matched_scatter")


if __name__=="__main__":
    run()
