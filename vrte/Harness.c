#include "Rte.h"
#include "Sched.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>
#include <math.h>
#define MAXLINE 8192
static Cell **watched; static size_t nw;
static FILE *tracefile;
static void sample_trace(void){size_t i;char v[128];if(!tracefile)return;fprintf(tracefile,"%.6f",Sched_Time()/1000.0);for(i=0;i<nw;i++)fprintf(tracefile,",%s",Rte_GetCellValue(watched[i],v,sizeof v)?v:"");fputc('\n',tracefile);fflush(tracefile);}
static void start(void){Sched_Start();}
static void tick(void){Sched_Start();Sched_Tick();sample_trace();}
int main(int argc,char **argv){char line[MAXLINE],value[128];FILE *in=stdin;size_t i;int failed=0;watched=calloc(Rte_CellCount()+1,sizeof *watched);if(!watched)return 2;if(argc>1){in=fopen(argv[1],"r");if(!in)return 2;}Sched_Reset();while(fgets(line,sizeof line,in)){char *cmd,*a,*b,*c,*v;Cell *cell=NULL;int ok=0;cmd=strtok(line," \t\r\n");if(!cmd||cmd[0]=='#')continue;a=strtok(NULL," \t\r\n");b=strtok(NULL," \t\r\n");c=strtok(NULL," \t\r\n");v=strtok(NULL," \t\r\n");if(a&&b&&c)cell=Rte_FindCell(a,b,c);
if(!strcmp(cmd,"quit")){puts("OK");break;}
else if(!strcmp(cmd,"reset")){Sched_Reset();ok=1;}
else if(!strcmp(cmd,"start")){start();sample_trace();ok=1;}
else if(!strcmp(cmd,"time")){printf("OK %.6f\n",Sched_Time()/1000.0);fflush(stdout);continue;}
else if(!strcmp(cmd,"cells")){printf("OK %zu\n",Rte_CellCount());fflush(stdout);continue;}
else if(!strcmp(cmd,"echo")){printf("OK %s\n",a?a:"");fflush(stdout);continue;}
else if(!strcmp(cmd,"set"))ok=v&&Rte_SetCellValue(cell,v);
else if(!strcmp(cmd,"force"))ok=v&&Rte_ForceCell(cell,v);
else if(!strcmp(cmd,"release"))ok=Rte_ReleaseOverride(cell);
else if(!strcmp(cmd,"get")){start();if(Rte_GetCellValue(cell,value,sizeof value)){printf("OK %s\n",value);fflush(stdout);continue;}}
else if(!strcmp(cmd,"watch")){if(cell&&!(cell->flags&UNVERIFIED)&&!tracefile){for(i=0;i<nw&&watched[i]!=cell;i++);if(i==nw)watched[nw++]=cell;ok=1;}}
else if(!strcmp(cmd,"unwatch")){if(!tracefile){for(i=0;i<nw&&watched[i]!=cell;i++);if(i<nw){memmove(watched+i,watched+i+1,(nw-i-1)*sizeof *watched);nw--;ok=1;}}}
else if(!strcmp(cmd,"trace")&&a&&!tracefile){tracefile=fopen(a,"w");if(tracefile){fprintf(tracefile,"time_ms");for(i=0;i<nw;i++)fprintf(tracefile,",%s.%s.%s",watched[i]->owner,watched[i]->port,watched[i]->element);fputc('\n',tracefile);ok=1;}}
else if(!strcmp(cmd,"tick")){tick();printf("OK %.6f",Sched_Time()/1000.0);for(i=0;i<nw;i++)printf(" %s",Rte_GetCellValue(watched[i],value,sizeof value)?value:"NA");puts("");fflush(stdout);continue;}
else if((!strcmp(cmd,"step")||!strcmp(cmd,"run"))&&a){char *end;double d=strtod(a,&end);double n=!strcmp(cmd,"run")?d*1000.0/TICK_US:d;if(*a&&!*end&&isfinite(n)&&n>=0&&n<=100000000&&fabs(n-floor(n+0.5))<1e-8){uint64_t j;for(j=0;j<(uint64_t)floor(n+0.5);j++)tick();ok=1;}}
puts(ok?"OK":"ERR invalid command, value, cell, override or timing");fflush(stdout);if(!ok){failed=1;if(in!=stdin)break;}}
if(tracefile)fclose(tracefile);if(in!=stdin)fclose(in);free(watched);return failed?1:0;}
