#include "Rte_Observer.h"
void Observer_Run(void){ uint16 a; a=Rte_IRead_Run_Feed_Value(); (void)Rte_Write_Result_Value(a+1); }
