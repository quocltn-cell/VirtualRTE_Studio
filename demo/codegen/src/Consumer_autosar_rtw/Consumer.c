#include "Rte_Consumer.h"
void Consumer_Run(void){ uint16 a; (void)Rte_Read_Feed_Value(&a); (void)Rte_Write_Result_Value(a*2); }
